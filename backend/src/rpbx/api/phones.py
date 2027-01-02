"""Desk phones: admin manages, operator reads. CSV import and export."""

import csv
import io
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import (
    csv_io,
    networks,
    phone_config,
    phone_refresh,
    phones,
    provisioning,
    softphone,
    tftp_window,
    web_password,
)
from rpbx.api.asterisk import request_apply
from rpbx.api.phone_settings import WebPasswordOut
from rpbx.asterisk.ami import AmiError
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import Extension, Phone, User

router = APIRouter(prefix="/phones", tags=["phones"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("phones.view"))]
Admin = Annotated[User, Depends(require("phones.manage"))]
Secrets = Annotated[User, Depends(require("phones.secrets"))]
Mac = Annotated[str, Path(max_length=20, description="MAC address, with or without separators")]

CSV_COLUMNS = ["mac", "vendor", "model", "extension", "label", "firmware", "more_extensions"]


class PhoneIn(BaseModel):
    vendor: str = Field(max_length=32, examples=["yealink"])
    model: str = Field(default="", max_length=64, examples=["T54W"])
    extension: str | None = Field(
        default=None,
        max_length=8,
        description="Extension of account 1; further accounts stay as they are",
        examples=["1001"],
    )
    accounts: list[Annotated[str, Field(max_length=8)] | None] | None = Field(
        default=None,
        max_length=16,
        description="Extensions of all accounts in order, null = account not in use. When sent, it "
        "counts instead of `extension`",
        examples=[["1001", "1002"]],
    )
    label: str = Field(default="", max_length=200, examples=["Reception desk"])
    firmware: str = Field(
        default="",
        max_length=64,
        description="Cisco 79xx: firmware load to run (files in the TFTP folder); empty = keep",
        examples=["SIP41.9-4-2SR3-1S"],
    )
    web_password: str | None = Field(
        default=None,
        description="Password of the phone's web page (Yealink, Grandstream, Cisco multiplatform). "
        'Not sent or null = no change; "" = remove, the phone keeps the one it has',
        repr=False,
    )


class PhoneCreate(PhoneIn):
    mac: str = Field(max_length=20, examples=["00:15:65:AB:CD:EF"])


class WebPasswordState(BaseModel):
    source: Literal["phone", "default"] | None = Field(
        description="Where the password in the settings file comes from; null = there is none"
    )
    set_at: datetime | None = Field(description="Last change of that password")
    fetched: bool = Field(
        description="The phone fetched its file after that change (not: it took the password)"
    )
    earlier: bool = Field(
        description="The phone once fetched a password: without a new one it keeps that"
    )


class PhoneOut(BaseModel):
    mac: str = Field(description="12 lowercase hex digits")
    vendor: str
    model: str
    extension: str | None = Field(description="Extension of account 1")
    accounts: list[str | None] = Field(
        description="Extensions of the accounts in order, null = account not in use"
    )
    max_accounts: int = Field(description="Accounts this brand and model can have")
    label: str
    firmware: str
    has_link: bool = Field(description="The phone has a provisioning link")
    fetched_at: datetime | None = Field(description="Last time the phone fetched its settings")
    fetched_ip: str | None
    settings_state: phone_refresh.SettingsState = Field(
        description="old = the phone has not fetched its settings since they changed; "
        "never = it has never fetched any"
    )
    old_extensions: list[str] = Field(
        description="Extensions the phone had at its last fetch and has no more in the panel"
    )
    web_password: WebPasswordState | None = Field(
        description="State of the web page password; null = not for this brand"
    )
    created_at: datetime
    updated_at: datetime


class ImportRowError(BaseModel):
    row: int
    field: str
    code: str
    message: str


class ImportReport(BaseModel):
    dry_run: bool
    total_rows: int
    valid_rows: int
    created: int
    errors: list[ImportRowError]


def _web_state(p: Phone, default: web_password.Current | None) -> WebPasswordState | None:
    if p.vendor not in web_password.RULES:
        return None
    now = web_password.current(p, default)
    return WebPasswordState(
        source=now.source if now else None,  # type: ignore[arg-type]
        set_at=now.set_at if now else None,
        fetched=now is not None and p.web_password_fetched == now.set_at,
        earlier=p.web_password_fetched is not None,
    )


async def _outs(request: Request, db: AsyncSession, rows: list[Phone]) -> list[PhoneOut]:
    box = request.app.state.secret_box
    default = await web_password.default(db)
    now = await phone_refresh.marks_now(db, request.app.state.settings, box, rows)
    return [_out(p, default, phone_refresh.settings_state(box, p, now)) for p in rows]


async def _one(request: Request, db: AsyncSession, phone: Phone) -> PhoneOut:
    return (await _outs(request, db, [phone]))[0]


def _out(
    p: Phone, default: web_password.Current | None, state: phone_refresh.SettingsState
) -> PhoneOut:
    return PhoneOut(
        mac=p.mac,
        vendor=p.vendor,
        model=p.model,
        extension=p.extension,
        accounts=p.by_position,
        max_accounts=phones.max_accounts(p.vendor, p.model),
        label=p.label,
        firmware=p.firmware,
        has_link=p.prov_token_hash is not None,
        fetched_at=p.prov_fetched_at,
        fetched_ip=p.prov_fetched_ip,
        settings_state=state,
        old_extensions=phone_refresh.old_extensions(p),
        web_password=_web_state(p, default),
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


async def _get(db: AsyncSession, mac: str) -> Phone:
    phone = await db.scalar(select(Phone).where(Phone.mac == phones.normalize_mac(mac)))
    if phone is None:
        raise AppError(404, "phone.not_found", "Phone not found")
    return phone


async def _apply_body(db: AsyncSession, phone: Phone, body: PhoneIn) -> None:
    phone.vendor = phones.validate_vendor(body.vendor)
    phone.model = phones.validate_model(body.model)
    phone.label = phones.validate_label(body.label)
    phone.firmware = phones.validate_firmware(body.firmware)
    wanted = [body.extension, *phone.by_position[1:]] if body.accounts is None else body.accounts
    numbers = [await phones.check_extension(db, n, mac=phone.mac) for n in wanted]
    phones.check_accounts(phone.vendor, phone.model, numbers)
    phone.set_accounts(numbers)


def _apply_web_password(request: Request, phone: Phone, sent: str | None) -> str | None:
    """Store what was sent; returns what changed, for the audit log (never the password)."""
    box = request.app.state.secret_box
    if phone.vendor not in web_password.RULES:
        if sent:
            web_password.validate(sent, [phone.vendor])  # refuses
        phone.web_password_fetched = None
        return "removed" if web_password.store(phone, box, None) else None
    if sent is None:
        if phone.web_password_enc:  # the brand may have changed
            web_password.validate(box.decrypt(phone.web_password_enc), [phone.vendor])
        return None
    if not web_password.store(phone, box, sent or None):
        return None
    return "set" if sent else "removed"


def _audit_web_password(
    db: AsyncSession, request: Request, user: User, phone: Phone, change: str | None
) -> None:
    if change:
        audit(
            db,
            "phone.web_password",
            actor=user,
            target=phone.mac,
            ip=client_ip(request),
            details={"change": change},
        )


def _set_token(request: Request, phone: Phone) -> str:
    token = provisioning.new_token()
    phone.prov_token_enc = request.app.state.secret_box.encrypt(token)
    phone.prov_token_hash = provisioning.token_hash(token)
    phone.prov_fetched_at = None
    phone.prov_fetched_ip = None
    return token


CISCO_79XX = "cisco-79xx"


def _needs_apply(before: tuple[str, list[str]] | None, after: tuple[str, list[str]] | None) -> bool:
    """A Cisco 79xx phone's extensions get their own SIP settings (no force_rport, see
    rpbx.asterisk.render): regenerate when such a phone comes, goes, or changes extensions."""
    if before == after:
        return False
    return any(v is not None and v[0] == CISCO_79XX and v[1] for v in (before, after))


def _details(p: Phone) -> dict:
    details = {"vendor": p.vendor, "model": p.model, "extension": p.extension}
    if len(p.by_position) > 1:
        details["accounts"] = p.by_position
    return {**details, "firmware": p.firmware}


@router.get("", response_model=list[PhoneOut], summary="List phones")
async def list_phones(request: Request, db: Db, _: Viewer) -> list[PhoneOut]:
    rows = await db.scalars(select(Phone).order_by(Phone.extension.nulls_last(), Phone.mac))
    return await _outs(request, db, list(rows))


async def add_phone(db: AsyncSession, request: Request, user: User, body: PhoneCreate) -> Phone:
    """The new phone, in the current transaction; the caller commits."""
    mac = phones.normalize_mac(body.mac)
    if await db.scalar(select(Phone.id).where(Phone.mac == mac)) is not None:
        raise AppError(409, "phone.exists", f"Phone {phones.format_mac(mac)} already exists")
    phone = Phone(mac=mac)
    await _apply_body(db, phone, body)
    web_change = _apply_web_password(request, phone, body.web_password)
    _set_token(request, phone)
    db.add(phone)
    audit(
        db, "phone.create", actor=user, target=mac, ip=client_ip(request), details=_details(phone)
    )
    _audit_web_password(db, request, user, phone, web_change)
    return phone


@router.post("", response_model=PhoneOut, status_code=201, summary="Add a phone (admin)")
async def create_phone(body: PhoneCreate, request: Request, db: Db, user: Admin) -> PhoneOut:
    phone = await add_phone(db, request, user, body)
    await db.commit()
    await db.refresh(phone)
    if _needs_apply(None, (phone.vendor, phone.numbers)):
        request_apply(request)
    return await _one(request, db, phone)


async def give_extension(
    db: AsyncSession, request: Request, user: User, mac: str, number: str
) -> Phone:
    """Puts an extension on a phone that is in the list and has none; the caller commits."""
    phone = await db.scalar(
        select(Phone)
        .where(Phone.mac == phones.normalize_mac(mac))
        .with_for_update(of=Phone)
        .execution_options(populate_existing=True)
    )
    if phone is None:
        raise AppError(404, "phone.not_found", "Phone not found")
    if phone.numbers:
        raise AppError(409, "phone.has_extension", "This phone has an extension already")
    phone.set_accounts([number])
    await tftp_window.close_window(request.app.state.redis, phone.mac)
    audit(
        db,
        "phone.update",
        actor=user,
        target=phone.mac,
        ip=client_ip(request),
        details=_details(phone),
    )
    return phone


@router.get("/export", summary="Export phones as CSV")
async def export_phones(db: Db, _: Viewer) -> Response:
    rows = await db.scalars(select(Phone).order_by(Phone.extension.nulls_last(), Phone.mac))
    body = csv_io.render(
        [
            [
                phones.format_mac(p.mac),
                p.vendor,
                p.model,
                p.extension or "",
                p.label,
                p.firmware,
                phones.more_extensions(p.by_position),
            ]
            for p in rows
        ],
        CSV_COLUMNS,
    )
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="phones.csv"'},
    )


@router.get("/import/template", summary="CSV template for importing phones")
async def import_template(_: Viewer) -> Response:
    body = csv_io.render(
        [
            ["00:15:65:AB:CD:01", "yealink", "T54W", "1001", "Reception", "", ""],
            ["C0:74:AD:00:00:02", "grandstream", "GRP2614", "1002", "", "", ""],
            ["00:1E:BE:00:00:03", "cisco-79xx", "7962", "1003", "", "SIP42.9-4-2SR3-1S", ""],
            ["C0:74:AD:00:00:04", "grandstream", "GXP1625", "1004", "", "", "1005"],
        ],
        CSV_COLUMNS,
    )
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="phones-template.csv"'},
    )


@router.post(
    "/import",
    response_model=ImportReport,
    summary="Import phones from CSV (admin); all rows or none",
    responses={422: {"model": ImportReport}},
)
async def import_phones(
    request: Request,
    db: Db,
    user: Admin,
    file: Annotated[UploadFile, File(description="UTF-8 CSV file: " + ",".join(CSV_COLUMNS))],
    dry_run: Annotated[bool, Query(description="Only check the file")] = True,
) -> ImportReport | JSONResponse:
    text = csv_io.decode(await file.read(csv_io.MAX_BYTES + 1))
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = {"mac", "vendor"} - set(header)
    if missing:
        raise AppError(
            422,
            "csv.missing_columns",
            f"Missing column(s): {', '.join(sorted(missing))}. Expected: {', '.join(CSV_COLUMNS)}",
        )
    reader.fieldnames = header

    errors: list[ImportRowError] = []
    valid: list[Phone] = []
    seen_mac: dict[str, int] = {}
    seen_ext: dict[str, int] = {}
    total = 0
    for i, raw in enumerate(reader, start=1):
        if i > csv_io.MAX_ROWS:
            raise AppError(422, "csv.too_many_rows", f"At most {csv_io.MAX_ROWS} rows per file")
        values = {k: (v or "").strip() for k, v in raw.items() if k}
        if not any(values.values()):
            continue
        total += 1
        row_errors: list[ImportRowError] = []

        def fail(field: str, exc: AppError) -> None:
            row_errors.append(  # noqa: B023 - used within this iteration only
                ImportRowError(row=i, field=field, code=exc.code, message=exc.message)  # noqa: B023
            )

        phone = Phone()
        for field, fn in (
            ("mac", phones.normalize_mac),
            ("vendor", phones.validate_vendor),
            ("model", phones.validate_model),
            ("label", phones.validate_label),
            ("firmware", phones.validate_firmware),
        ):
            try:
                setattr(phone, field, fn(values.get(field, "")))
            except AppError as exc:
                fail(field, exc)
        numbers: list[str | None] = []
        for field, listed in (
            ("extension", [values.get("extension")]),
            ("more_extensions", phones.split_more(values.get("more_extensions", ""))),
        ):
            for number in listed:
                try:
                    numbers.append(
                        await phones.check_extension(db, number, mac=getattr(phone, "mac", None))
                    )
                except AppError as exc:
                    fail(field, exc)
        if not row_errors:
            try:
                phones.check_accounts(phone.vendor, phone.model, numbers)
                phone.set_accounts(numbers)
            except AppError as exc:
                fail("more_extensions", exc)
        mac = getattr(phone, "mac", None)
        if mac:
            if mac in seen_mac:
                row_errors.append(
                    ImportRowError(
                        row=i,
                        field="mac",
                        code="phone.duplicate_in_file",
                        message=f"Also in row {seen_mac[mac]}",
                    )
                )
            elif await db.scalar(select(Phone.id).where(Phone.mac == mac)) is not None:
                row_errors.append(
                    ImportRowError(
                        row=i,
                        field="mac",
                        code="phone.exists",
                        message=f"Phone {phones.format_mac(mac)} already exists",
                    )
                )
            seen_mac.setdefault(mac, i)
        for position, ext in enumerate(numbers):
            if not ext:
                continue
            if seen_ext.get(ext, i) != i:
                row_errors.append(
                    ImportRowError(
                        row=i,
                        field="more_extensions" if position else "extension",
                        code="phone.duplicate_in_file",
                        message=f"Also in row {seen_ext[ext]}",
                    )
                )
            seen_ext.setdefault(ext, i)
        if row_errors:
            errors.extend(row_errors)
        else:
            valid.append(phone)

    report = ImportReport(
        dry_run=dry_run, total_rows=total, valid_rows=len(valid), created=0, errors=errors
    )
    if errors and not dry_run:
        return JSONResponse(status_code=422, content=report.model_dump())
    if dry_run:
        return report
    needs_apply = any(_needs_apply(None, (p.vendor, p.numbers)) for p in valid)
    for phone in valid:
        _set_token(request, phone)
    db.add_all(valid)
    audit(
        db,
        "phone.import",
        actor=user,
        ip=client_ip(request),
        details={"count": len(valid), "file": (file.filename or "")[:100]},
    )
    await db.commit()
    report.created = len(valid)
    if needs_apply:
        request_apply(request)
    return report


@router.put("/{mac}", response_model=PhoneOut, summary="Change a phone (admin)")
async def update_phone(mac: Mac, body: PhoneIn, request: Request, db: Db, user: Admin) -> PhoneOut:
    phone = await _get(db, mac)
    before = (phone.vendor, phone.model, phone.by_position)
    await _apply_body(db, phone, body)
    if body.web_password is not None:  # whoever sets it can open the phone's web page
        need(user, "phones.secrets")
    web_change = _apply_web_password(request, phone, body.web_password)
    after = (phone.vendor, phone.model, phone.by_position)
    if after != before:
        await tftp_window.close_window(request.app.state.redis, phone.mac)
    audit(
        db,
        "phone.update",
        actor=user,
        target=phone.mac,
        ip=client_ip(request),
        details=_details(phone),
    )
    _audit_web_password(db, request, user, phone, web_change)
    await db.commit()
    await db.refresh(phone)
    if _needs_apply((before[0], before[2]), (after[0], after[2])):
        request_apply(request)
    return await _one(request, db, phone)


@router.get(
    "/{mac}/web-password",
    response_model=WebPasswordOut,
    summary="Reveal the web page password RaushPBX has for the phone (admin, audited)",
)
async def reveal_web_password(mac: Mac, request: Request, db: Db, user: Secrets) -> WebPasswordOut:
    phone = await _get(db, mac)
    now = web_password.current(phone, await web_password.default(db))
    if now is None:
        raise AppError(404, "phone.web_password_not_set", "No web password is set for this phone")
    audit(
        db,
        "phone.reveal_web_password",
        actor=user,
        target=phone.mac,
        ip=client_ip(request),
        details={"source": now.source},
    )
    await db.commit()
    password = request.app.state.secret_box.decrypt(now.password_enc)
    return WebPasswordOut(password=password, source=now.source)


@router.delete("/{mac}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a phone (admin)")
async def delete_phone(mac: Mac, request: Request, db: Db, user: Admin) -> Response:
    phone = await _get(db, mac)
    await tftp_window.close_window(request.app.state.redis, phone.mac)
    await phone_refresh.forget_sent(request.app.state.redis, phone.mac)
    gone = (phone.vendor, phone.numbers)
    await db.delete(phone)
    audit(db, "phone.delete", actor=user, target=phone.mac, ip=client_ip(request))
    await db.commit()
    if _needs_apply(gone, None):
        request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class ConfigOut(BaseModel):
    file_name: str = Field(description="The file the phone asks for")
    content: str
    web_password_hidden: bool = Field(
        description="The real file has the web page password where this one has asterisks"
    )


@router.get(
    "/{mac}/config",
    response_model=ConfigOut,
    summary="The phone's settings file, with the SIP password (admin, audited)",
)
async def phone_config_file(mac: Mac, request: Request, db: Db, user: Secrets) -> ConfigOut:
    phone = await _get(db, mac)
    values = await phones.phone_settings(
        db, request.app.state.settings, request.app.state.secret_box, phone
    )
    hidden = values.web_password is not None
    if hidden:
        values = replace(values, web_password=web_password.HIDDEN)
    file_name = phone_config.file_name(phone.vendor, phone.mac, phone.model)
    content = phone_config.render(phone.vendor, values)
    audit(db, "phone.view_config", actor=user, target=phone.mac, ip=client_ip(request))
    await db.commit()
    return ConfigOut(file_name=file_name, content=content, web_password_hidden=hidden)


class LinkOut(BaseModel):
    url: str | None = Field(description="Provisioning link (base); null = no link")
    file_name: str = Field(description="The file the phone asks for under the link")
    file_url: str | None
    fetched_at: datetime | None
    fetched_ip: str | None


async def _link(request: Request, db: AsyncSession, phone: Phone) -> LinkOut:
    token = (
        request.app.state.secret_box.decrypt(phone.prov_token_enc) if phone.prov_token_enc else None
    )
    url = (
        await phones.provision_base_url(db, request.app.state.settings, token, phone.vendor)
        if token
        else None
    )
    if token and url is None:
        raise AppError(
            503, "phone.no_server_address", "The PBX address on the phone LAN is not known"
        )
    file_name = phone_config.file_name(phone.vendor, phone.mac, phone.model)
    return LinkOut(
        url=url,
        file_name=file_name,
        file_url=f"{url.rstrip('/')}/{file_name}" if url else None,
        fetched_at=phone.prov_fetched_at,
        fetched_ip=phone.prov_fetched_ip,
    )


@router.get(
    "/{mac}/provisioning",
    response_model=LinkOut,
    summary="The phone's provisioning link (admin, audited: it gives the SIP password)",
)
async def get_link(mac: Mac, request: Request, db: Db, user: Secrets) -> LinkOut:
    phone = await _get(db, mac)
    out = await _link(request, db, phone)
    if out.url:
        audit(db, "phone.view_link", actor=user, target=phone.mac, ip=client_ip(request))
        await db.commit()
    return out


@router.post(
    "/{mac}/provisioning",
    response_model=LinkOut,
    summary="Make a new provisioning link; the old one stops working (admin, audited)",
)
async def renew_link(mac: Mac, request: Request, db: Db, user: Secrets) -> LinkOut:
    phone = await _get(db, mac)
    _set_token(request, phone)
    audit(db, "phone.renew_link", actor=user, target=phone.mac, ip=client_ip(request))
    await db.commit()
    await db.refresh(phone)
    return await _link(request, db, phone)


@router.delete(
    "/{mac}/provisioning",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove the provisioning link (admin, audited)",
)
async def revoke_link(mac: Mac, request: Request, db: Db, user: Admin) -> Response:
    phone = await _get(db, mac)
    phone.prov_token_enc = None
    phone.prov_token_hash = None
    audit(db, "phone.revoke_link", actor=user, target=phone.mac, ip=client_ip(request))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class SoftphoneLinkOut(BaseModel):
    url: str = Field(description="One-time setup link for Linphone and similar apps")
    qr: str = Field(description="The link as a QR code (SVG data URI)")
    expires_in: int = Field(description="Seconds the link stays valid; it works once")
    server: str
    port: int
    username: str


@router.post(
    "/softphone/{number}",
    response_model=SoftphoneLinkOut,
    summary="One-time softphone setup link and QR code for an extension (admin, audited)",
)
async def softphone_link(
    number: Annotated[str, Path(pattern=r"^[0-9]{1,8}$")], request: Request, db: Db, user: Secrets
) -> SoftphoneLinkOut:
    ext = await db.scalar(select(Extension).where(Extension.number == number))
    if ext is None:
        raise AppError(404, "extension.not_found", f"Extension {number} not found")
    settings = request.app.state.settings
    server = await networks.pbx_address(db, settings)
    if server is None:
        raise AppError(
            503, "phone.no_server_address", "The PBX address on the phone LAN is not known"
        )
    token = provisioning.new_token()
    redis = request.app.state.redis
    old = await redis.get(softphone.extension_key(number))
    if old:
        await redis.delete(old)
    key = softphone.redis_key(token)
    ttl = softphone.SOFTPHONE_LINK_SECONDS
    await redis.set(key, softphone.binding(ext.id, number, ext.secret_enc), ex=ttl)
    await redis.set(softphone.extension_key(number), key, ex=ttl)
    url = f"http://{server}:{settings.prov_port}/s/{token}/{softphone.FILE_NAME}"
    audit(db, "extension.softphone_link", actor=user, target=number, ip=client_ip(request))
    await db.commit()
    return SoftphoneLinkOut(
        url=url,
        qr=softphone.qr_data_uri(url),
        expires_in=softphone.SOFTPHONE_LINK_SECONDS,
        server=server,
        port=phone_config.SIP_PORT,
        username=number,
    )


class TftpOut(BaseModel):
    server: str | None = Field(description="TFTP server address to give the phone (option 150)")
    file_name: str = Field(description="The phone's own file, with its SIP password")
    open: bool = Field(description="The phone may fetch its own file now")
    expires_in: int | None = Field(description="Seconds until the file closes by itself")
    registration_check: bool | None = Field(
        description="The file also closes when the phone's extensions have registered (false: "
        "Asterisk could not be asked when it was opened, so only the time limit closes it)"
    )
    missing: list[str] | None = Field(
        description="While open: extensions that have not registered yet. The file closes when "
        "there are none. null = not known"
    )
    fetched_at: datetime | None = Field(description="Last fetch of the file while open")
    fetched_ip: str | None
    password_length: int | None = Field(
        description="Length of the longest SIP password (older firmware may refuse long ones)"
    )
    password_lengths: dict[str, int] = Field(
        description="Length of the SIP password of each of the phone's extensions"
    )


async def _tftp_phone(db: AsyncSession, mac: str) -> Phone:
    phone = await _get(db, mac)
    if phone.vendor != "cisco-79xx":
        raise AppError(409, "phone.not_tftp", "Only Cisco 79xx phones are set up over TFTP")
    return phone


async def _contacts(request: Request) -> list[dict[str, str]] | None:
    """Registrations on Asterisk; None = it cannot be asked."""
    ami = getattr(request.app.state, "ami", None)
    try:
        return None if ami is None else await ami.pjsip_contacts()
    except AmiError:
        return None


async def _tftp_state(request: Request, db: AsyncSession, phone: Phone) -> TftpOut:
    settings = request.app.state.settings
    state = await tftp_window.get_window(request.app.state.redis, phone.mac)
    window, ttl = state if state else (None, None)
    rows = (await db.scalars(select(Extension).where(Extension.number.in_(phone.numbers)))).all()
    box = request.app.state.secret_box
    lengths = {e.number: len(box.decrypt(e.secret_enc)) for e in rows}
    missing = None
    if window is not None and window.contacts is not None:
        events = await _contacts(request)
        if events is not None:
            missing = tftp_window.missing(window, events, [e.number for e in rows if e.enabled])
    return TftpOut(
        server=await networks.pbx_address(db, settings),
        file_name=phone_config.file_name(phone.vendor, phone.mac, phone.model),
        open=window is not None,
        expires_in=ttl,
        registration_check=None if window is None else window.contacts is not None,
        fetched_at=(
            datetime.fromtimestamp(window.fetched_at, UTC) if window and window.fetched_at else None
        ),
        fetched_ip=window.fetched_ip if window else None,
        missing=missing,
        password_length=max(lengths.values(), default=None),
        password_lengths=lengths,
    )


@router.get("/{mac}/tftp", response_model=TftpOut, summary="TFTP state of a Cisco 79xx phone")
async def get_tftp(mac: Mac, request: Request, db: Db, _: Viewer) -> TftpOut:
    return await _tftp_state(request, db, await _tftp_phone(db, mac))


@router.post(
    "/{mac}/tftp",
    response_model=TftpOut,
    summary="Let a Cisco 79xx phone fetch its own file for 15 minutes, until its extensions "
    "have registered (admin, audited)",
)
async def open_tftp(mac: Mac, request: Request, db: Db, user: Secrets) -> TftpOut:
    phone = await _tftp_phone(db, mac)
    await phones.phone_settings(
        db, request.app.state.settings, request.app.state.secret_box, phone
    )  # refuses a phone without extension or without a known PBX address
    window = await tftp_window.open_window(
        request.app.state.redis, phone.mac, phone.by_position, await _contacts(request)
    )
    audit(
        db,
        "phone.tftp_open",
        actor=user,
        target=phone.mac,
        ip=client_ip(request),
        details={
            "extension": ", ".join(phone.numbers),
            "registration_check": window.contacts is not None,
        },
    )
    await db.commit()
    return await _tftp_state(request, db, phone)


@router.delete(
    "/{mac}/tftp",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Close a Cisco 79xx phone's own file now (admin, audited)",
)
async def close_tftp(mac: Mac, request: Request, db: Db, user: Admin) -> Response:
    phone = await _tftp_phone(db, mac)
    if await tftp_window.close_window(request.app.state.redis, phone.mac):
        audit(
            db,
            "phone.tftp_close",
            actor=user,
            target=phone.mac,
            ip=client_ip(request),
            details={"reason": "admin"},
        )
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class UpdateOut(BaseModel):
    settings_state: phone_refresh.SettingsState
    old_extensions: list[str]
    fetched_at: datetime | None
    registered: list[str] = Field(
        description="Extensions this phone is registered with now, old ones included"
    )
    send: phone_refresh.SendState = Field(
        description="ready = the phone can be told to fetch its settings; otherwise why not"
    )
    sent_at: datetime | None = Field(description="When it was told last (kept for an hour)")
    result: phone_refresh.SendResult | None = Field(
        description="What came of it, decided by the phone's fetch: sent alone is not success"
    )


async def _update_state(request: Request, db: AsyncSession, phone: Phone) -> UpdateOut:
    state = request.app.state
    now = await phone_refresh.marks_now(db, state.settings, state.secret_box, [phone])
    live = await phone_refresh.look(getattr(state, "ami", None), phone)
    sent_at, result = await phone_refresh.sent(state.redis, phone)
    return UpdateOut(
        settings_state=phone_refresh.settings_state(state.secret_box, phone, now),
        old_extensions=phone_refresh.old_extensions(phone),
        fetched_at=phone.prov_fetched_at,
        registered=live.registered,
        send=live.send,
        sent_at=sent_at,
        result=result,
    )


@router.get(
    "/{mac}/update",
    response_model=UpdateOut,
    summary="Does the phone have its current settings, and can it be told to fetch them?",
)
async def get_update(mac: Mac, request: Request, db: Db, _: Viewer) -> UpdateOut:
    return await _update_state(request, db, await _get(db, mac))


@router.post(
    "/{mac}/update",
    response_model=UpdateOut,
    summary="Tell the phone to fetch its settings; never during a call (admin, audited)",
)
async def send_update(mac: Mac, request: Request, db: Db, user: Admin) -> UpdateOut:
    phone = await _get(db, mac)
    state = request.app.state
    if phone_refresh.can_notify(phone.vendor, phone.model):
        # Refuses a phone whose file could not be made.
        await phones.phone_settings(db, state.settings, state.secret_box, phone)
    ip = await phone_refresh.send(state.redis, getattr(state, "ami", None), phone)
    audit(
        db,
        "phone.send_settings",
        actor=user,
        target=phone.mac,
        ip=client_ip(request),
        details={"extension": ", ".join(phone.numbers), "to": ip},
    )
    await db.commit()
    return await _update_state(request, db, phone)

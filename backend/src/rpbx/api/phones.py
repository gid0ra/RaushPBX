"""Desk phones: admin manages, operator reads. CSV import and export."""

import csv
import io
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import csv_io, phone_config, phones, provisioning, softphone
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import Extension, Phone, User

router = APIRouter(prefix="/phones", tags=["phones"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]
Mac = Annotated[str, Path(max_length=20, description="MAC address, with or without separators")]

CSV_COLUMNS = ["mac", "vendor", "model", "extension", "label"]


class PhoneIn(BaseModel):
    vendor: str = Field(max_length=32, examples=["yealink"])
    model: str = Field(default="", max_length=64, examples=["T54W"])
    extension: str | None = Field(default=None, max_length=8, examples=["1001"])
    label: str = Field(default="", max_length=200, examples=["Reception desk"])


class PhoneCreate(PhoneIn):
    mac: str = Field(max_length=20, examples=["00:15:65:AB:CD:EF"])


class PhoneOut(BaseModel):
    mac: str = Field(description="12 lowercase hex digits")
    vendor: str
    model: str
    extension: str | None
    label: str
    has_link: bool = Field(description="The phone has a provisioning link")
    fetched_at: datetime | None = Field(description="Last time the phone fetched its settings")
    fetched_ip: str | None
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


def _out(p: Phone) -> PhoneOut:
    return PhoneOut(
        mac=p.mac,
        vendor=p.vendor,
        model=p.model,
        extension=p.extension,
        label=p.label,
        has_link=p.prov_token_hash is not None,
        fetched_at=p.prov_fetched_at,
        fetched_ip=p.prov_fetched_ip,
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
    phone.extension = await phones.check_extension(db, body.extension, mac=phone.mac)


def _set_token(request: Request, phone: Phone) -> str:
    token = provisioning.new_token()
    phone.prov_token_enc = request.app.state.secret_box.encrypt(token)
    phone.prov_token_hash = provisioning.token_hash(token)
    phone.prov_fetched_at = None
    phone.prov_fetched_ip = None
    return token


def _details(p: Phone) -> dict:
    return {"vendor": p.vendor, "model": p.model, "extension": p.extension}


@router.get("", response_model=list[PhoneOut], summary="List phones")
async def list_phones(db: Db, _: Viewer) -> list[PhoneOut]:
    rows = await db.scalars(select(Phone).order_by(Phone.extension.nulls_last(), Phone.mac))
    return [_out(p) for p in rows]


@router.post("", response_model=PhoneOut, status_code=201, summary="Add a phone (admin)")
async def create_phone(body: PhoneCreate, request: Request, db: Db, user: Admin) -> PhoneOut:
    mac = phones.normalize_mac(body.mac)
    if await db.scalar(select(Phone.id).where(Phone.mac == mac)) is not None:
        raise AppError(409, "phone.exists", f"Phone {phones.format_mac(mac)} already exists")
    phone = Phone(mac=mac)
    await _apply_body(db, phone, body)
    _set_token(request, phone)
    db.add(phone)
    audit(
        db, "phone.create", actor=user, target=mac, ip=client_ip(request), details=_details(phone)
    )
    await db.commit()
    await db.refresh(phone)
    return _out(phone)


@router.get("/export", summary="Export phones as CSV")
async def export_phones(db: Db, _: Viewer) -> Response:
    rows = await db.scalars(select(Phone).order_by(Phone.extension.nulls_last(), Phone.mac))
    body = csv_io.render(
        [[phones.format_mac(p.mac), p.vendor, p.model, p.extension or "", p.label] for p in rows],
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
            ["00:15:65:AB:CD:01", "yealink", "T54W", "1001", "Reception"],
            ["C0:74:AD:00:00:02", "grandstream", "GRP2614", "1002", ""],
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
    file: Annotated[
        UploadFile, File(description="UTF-8 CSV file: mac,vendor,model,extension,label")
    ],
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
        ):
            try:
                setattr(phone, field, fn(values.get(field, "")))
            except AppError as exc:
                fail(field, exc)
        try:
            phone.extension = await phones.check_extension(
                db, values.get("extension"), mac=getattr(phone, "mac", None)
            )
        except AppError as exc:
            fail("extension", exc)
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
        ext = getattr(phone, "extension", None)
        if ext:
            if ext in seen_ext:
                row_errors.append(
                    ImportRowError(
                        row=i,
                        field="extension",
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
    return report


@router.put("/{mac}", response_model=PhoneOut, summary="Change a phone (admin)")
async def update_phone(mac: Mac, body: PhoneIn, request: Request, db: Db, user: Admin) -> PhoneOut:
    phone = await _get(db, mac)
    await _apply_body(db, phone, body)
    audit(
        db,
        "phone.update",
        actor=user,
        target=phone.mac,
        ip=client_ip(request),
        details=_details(phone),
    )
    await db.commit()
    await db.refresh(phone)
    return _out(phone)


@router.delete("/{mac}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a phone (admin)")
async def delete_phone(mac: Mac, request: Request, db: Db, user: Admin) -> Response:
    phone = await _get(db, mac)
    await db.delete(phone)
    audit(db, "phone.delete", actor=user, target=phone.mac, ip=client_ip(request))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class ConfigOut(BaseModel):
    file_name: str = Field(description="The file the phone asks for")
    content: str


@router.get(
    "/{mac}/config",
    response_model=ConfigOut,
    summary="The phone's settings file, with the SIP password (admin, audited)",
)
async def phone_config_file(mac: Mac, request: Request, db: Db, user: Admin) -> ConfigOut:
    phone = await _get(db, mac)
    values = await phones.phone_settings(
        db, request.app.state.settings, request.app.state.secret_box, phone
    )
    file_name = phone_config.file_name(phone.vendor, phone.mac)
    content = phone_config.render(phone.vendor, values)
    audit(db, "phone.view_config", actor=user, target=phone.mac, ip=client_ip(request))
    await db.commit()
    return ConfigOut(file_name=file_name, content=content)


class LinkOut(BaseModel):
    url: str | None = Field(description="Provisioning link (base); null = no link")
    file_name: str = Field(description="The file the phone asks for under the link")
    file_url: str | None
    fetched_at: datetime | None
    fetched_ip: str | None


def _link(request: Request, phone: Phone) -> LinkOut:
    token = (
        request.app.state.secret_box.decrypt(phone.prov_token_enc) if phone.prov_token_enc else None
    )
    url = phones.provision_base_url(request.app.state.settings, token) if token else None
    if token and url is None:
        raise AppError(
            503, "phone.no_server_address", "The PBX address on the phone LAN is not known"
        )
    file_name = phone_config.file_name(phone.vendor, phone.mac)
    return LinkOut(
        url=url,
        file_name=file_name,
        file_url=f"{url}{file_name}" if url else None,
        fetched_at=phone.prov_fetched_at,
        fetched_ip=phone.prov_fetched_ip,
    )


@router.get(
    "/{mac}/provisioning",
    response_model=LinkOut,
    summary="The phone's provisioning link (admin, audited: it gives the SIP password)",
)
async def get_link(mac: Mac, request: Request, db: Db, user: Admin) -> LinkOut:
    phone = await _get(db, mac)
    out = _link(request, phone)
    if out.url:
        audit(db, "phone.view_link", actor=user, target=phone.mac, ip=client_ip(request))
        await db.commit()
    return out


@router.post(
    "/{mac}/provisioning",
    response_model=LinkOut,
    summary="Make a new provisioning link; the old one stops working (admin, audited)",
)
async def renew_link(mac: Mac, request: Request, db: Db, user: Admin) -> LinkOut:
    phone = await _get(db, mac)
    _set_token(request, phone)
    audit(db, "phone.renew_link", actor=user, target=phone.mac, ip=client_ip(request))
    await db.commit()
    await db.refresh(phone)
    return _link(request, phone)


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
    number: Annotated[str, Path(pattern=r"^[0-9]{1,8}$")], request: Request, db: Db, user: Admin
) -> SoftphoneLinkOut:
    ext = await db.scalar(select(Extension).where(Extension.number == number))
    if ext is None:
        raise AppError(404, "extension.not_found", f"Extension {number} not found")
    settings = request.app.state.settings
    server = phone_config.lan_address(settings.lan_cidr, settings.pbx_address)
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

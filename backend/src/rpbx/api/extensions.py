from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import callers as caller_rules
from rpbx import phones, voicemail
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.crypto import SecretBox
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.extensions import (
    SHORT_SIP_PASSWORD_LENGTH,
    SIP_PASSWORD_LENGTH,
    new_sip_password,
    new_voicemail_pin,
    validate_call_waiting,
    validate_display_name,
    validate_number,
    validate_recording,
    validate_sip_password,
    validate_voicemail_pin,
)
from rpbx.menus import menus_using_extension
from rpbx.models import Extension, User
from rpbx.ring_groups import destination_users, groups_using_extension, queues_using_extension
from rpbx.routes import validate_caller_id, validate_permission

router = APIRouter(prefix="/extensions", tags=["extensions"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("extensions.view"))]
Admin = Annotated[User, Depends(require("extensions.manage"))]
Secrets = Annotated[User, Depends(require("extensions.secrets"))]
Number = Annotated[str, Path(pattern=r"^\d{1,8}$")]


class CallerPlace(BaseModel):
    type: Literal["extension", "voicemail", "announcement", "allow"] = Field(
        description="voicemail: of the extension itself; allow: only for calls from outside"
    )
    target: str | None = Field(
        default=None, max_length=9, description="Extension number, or sound id of an announcement"
    )


class Callers(BaseModel):
    """Who may call an extension; everybody else goes to another place."""

    extensions: list[str] = Field(default=[], description="These may call")
    groups: list[str] = Field(default=[], description="The members of these ring groups may call")
    other: CallerPlace = Field(description="Where everybody else goes")
    outside: CallerPlace | None = Field(
        default=None, description="Calls from outside; empty = as everybody else"
    )


class ExtensionOut(BaseModel):
    number: str
    display_name: str
    call_permission: str = "national"
    outbound_caller_id: str | None = None
    call_waiting: str = "default"
    recording: str = "default"
    enabled: bool
    voicemail: bool = False
    callers: Callers | None = Field(default=None, description="Empty = everybody may call it")
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ExtensionCreated(ExtensionOut):
    password: str = Field(description="SIP password, shown once here and later via /secret")


class ExtensionPage(BaseModel):
    items: list[ExtensionOut]
    total: int
    page: int
    page_size: int


class ExtensionCreate(BaseModel):
    number: str = Field(max_length=8, examples=["1010"])
    display_name: str = Field(max_length=200, examples=["Reception"])
    password: str | None = Field(default=None, description="Leave empty to generate one")
    outbound_caller_id: str | None = Field(
        default=None, max_length=24, description="Caller ID for outside calls; empty = trunk's"
    )
    call_permission: str = Field(
        default="national",
        max_length=16,
        description="internal, local, mobile, national or international",
    )
    call_waiting: str = Field(
        default="default",
        max_length=16,
        description="A second call during a call: default (the call settings), on or off",
    )
    recording: str = Field(
        default="default",
        max_length=16,
        description="Recording of its calls: default (the main switch), always, ask (key code) "
        "or never, which wins over every other rule in a call",
    )
    enabled: bool = True
    voicemail: bool = False
    voicemail_pin: str | None = Field(
        default=None, max_length=8, description="4-8 digits; empty = generated"
    )
    callers: Callers | None = Field(default=None, description="Empty = everybody may call it")


class ExtensionUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None
    password: str | None = None
    outbound_caller_id: str | None = Field(
        default=None, max_length=24, description='Send "" to remove'
    )
    call_permission: str | None = Field(default=None, max_length=16)
    call_waiting: str | None = Field(default=None, max_length=16)
    recording: str | None = Field(default=None, max_length=16)
    voicemail: bool | None = None
    voicemail_pin: str | None = Field(default=None, max_length=8)
    callers: Callers | None = Field(default=None, description="Send null for everybody")


class SecretOut(BaseModel):
    number: str
    password: str


class PinOut(BaseModel):
    number: str
    pin: str


def box(request: Request) -> SecretBox:
    return request.app.state.secret_box


async def _get(db: AsyncSession, number: str) -> Extension:
    ext = await db.scalar(select(Extension).where(Extension.number == number))
    if ext is None:
        raise AppError(404, "extension.not_found", f"Extension {number} does not exist")
    return ext


def _callers(value: Callers | None) -> dict | None:
    return None if value is None else value.model_dump()


def _recording(user: User, old: str, new: str) -> str:
    new = validate_recording(new)
    if new != old:
        need(user, "recordings.settings")
    return new


@router.get("", response_model=ExtensionPage, summary="List extensions")
async def list_extensions(
    db: Db,
    _user: Viewer,
    search: Annotated[str | None, Query(max_length=64)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ExtensionPage:
    query = select(Extension)
    if search:
        like = f"%{search.strip()}%"
        query = query.where(or_(Extension.number.like(like), Extension.display_name.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = await db.scalars(
        query.order_by(Extension.number).offset((page - 1) * page_size).limit(page_size)
    )
    return ExtensionPage(
        items=[ExtensionOut.model_validate(e) for e in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=ExtensionCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an extension (admin)",
)
async def create_extension(
    body: ExtensionCreate, request: Request, db: Db, user: Admin
) -> ExtensionCreated:
    settings = request.app.state.settings
    number = validate_number(body.number.strip(), settings.extension_min, settings.extension_max)
    name = validate_display_name(body.display_name)
    password = validate_sip_password(body.password) if body.password else new_sip_password()
    if await db.scalar(select(Extension.id).where(Extension.number == number)):
        raise AppError(409, "extension.exists", f"Extension {number} already exists")

    ext = Extension(
        number=number,
        display_name=name,
        secret_enc=box(request).encrypt(password),
        outbound_caller_id=validate_caller_id(
            body.outbound_caller_id, "extension.invalid_caller_id"
        ),
        call_permission=validate_permission(body.call_permission),
        call_waiting=validate_call_waiting(body.call_waiting),
        recording=_recording(user, "default", body.recording),
        enabled=body.enabled,
        voicemail=body.voicemail,
        callers=await caller_rules.clean(
            db, _callers(body.callers), number=number, voicemail=body.voicemail
        ),
    )
    if body.voicemail or body.voicemail_pin:
        pin = validate_voicemail_pin(body.voicemail_pin, number) if body.voicemail_pin else None
        ext.voicemail_pin_enc = box(request).encrypt(pin or new_voicemail_pin(number))
    # A message that reached the old mailbox after its extension was deleted (before Asterisk
    # reloaded) must not go to the new owner of the number.
    voicemail.purge_mailbox(request.app.state.settings.voicemail_dir, number)
    db.add(ext)
    audit(
        db,
        "extension.create",
        actor=user,
        target=number,
        ip=client_ip(request),
        details={
            "call_permission": ext.call_permission,
            "voicemail": ext.voicemail,
            "recording": ext.recording,
            "callers": ext.callers,
        },
    )
    await db.commit()
    request_apply(request)
    await db.refresh(ext)
    return ExtensionCreated(**ExtensionOut.model_validate(ext).model_dump(), password=password)


@router.get("/{number}", response_model=ExtensionOut, summary="Get one extension")
async def get_extension(number: Number, db: Db, _user: Viewer) -> Extension:
    return await _get(db, number)


@router.patch("/{number}", response_model=ExtensionOut, summary="Update an extension (admin)")
async def update_extension(
    number: Number, body: ExtensionUpdate, request: Request, db: Db, user: Admin
) -> Extension:
    ext = await _get(db, number)
    changed: list[str] = []
    if body.display_name is not None:
        ext.display_name = validate_display_name(body.display_name)
        changed.append("display_name")
    if body.enabled is not None:
        ext.enabled = body.enabled
        changed.append("enabled")
    # Whoever sets the password or the PIN knows it: it opens the extension, or its mailbox.
    if body.password is not None:
        need(user, "extensions.secrets")
        ext.secret_enc = box(request).encrypt(validate_sip_password(body.password))
        changed.append("password")
    details: dict[str, object] = {}
    if body.call_permission is not None:
        permission = validate_permission(body.call_permission)
        if permission != ext.call_permission:
            # Security relevant (toll fraud): keep the old and new level in the audit log.
            details["call_permission"] = {"from": ext.call_permission, "to": permission}
            ext.call_permission = permission
            changed.append("call_permission")
    if body.call_waiting is not None:
        waiting = validate_call_waiting(body.call_waiting)
        if waiting != ext.call_waiting:
            details["call_waiting"] = {"from": ext.call_waiting, "to": waiting}
            ext.call_waiting = waiting
            changed.append("call_waiting")
    if body.recording is not None:
        recording = _recording(user, ext.recording, body.recording)
        if recording != ext.recording:
            details["recording"] = {"from": ext.recording, "to": recording}
            ext.recording = recording
            changed.append("recording")
    if body.voicemail_pin is not None:
        if ext.voicemail_pin_enc is not None:  # without one the mailbox was never on
            need(user, "extensions.secrets")
        pin = validate_voicemail_pin(body.voicemail_pin, number)
        ext.voicemail_pin_enc = box(request).encrypt(pin)
        changed.append("voicemail_pin")
    if body.voicemail is not None and body.voicemail != ext.voicemail:
        ext.voicemail = body.voicemail
        changed.append("voicemail")
        if ext.voicemail and ext.voicemail_pin_enc is None:
            ext.voicemail_pin_enc = box(request).encrypt(new_voicemail_pin(number))
    if "callers" in body.model_fields_set:
        rule = await caller_rules.clean(
            db, _callers(body.callers), number=number, voicemail=ext.voicemail
        )
        if rule != ext.callers:
            if rule is not None and ext.callers is None:
                await caller_rules.check_no_queue(db, number)
            details["callers"] = {"from": ext.callers, "to": rule}
            ext.callers = rule
            changed.append("callers")
    elif {"type": "voicemail"} in caller_rules.places(ext.callers) and not ext.voicemail:
        raise AppError(
            409,
            "callers.voicemail_needed",
            f"Callers who may not call extension {number} go to its voicemail",
        )
    if "outbound_caller_id" in body.model_fields_set:
        cid = validate_caller_id(body.outbound_caller_id, "extension.invalid_caller_id")
        if cid != ext.outbound_caller_id:
            ext.outbound_caller_id = cid
            changed.append("outbound_caller_id")
    if changed:
        audit(
            db,
            "extension.update",
            actor=user,
            target=number,
            ip=client_ip(request),
            details={"fields": changed, **details},
        )
        await db.commit()
        request_apply(request)
        await db.refresh(ext)
    return ext


@router.delete(
    "/{number}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an extension (admin)"
)
async def delete_extension(number: Number, request: Request, db: Db, user: Admin) -> Response:
    ext = await _get(db, number)
    users = [f"voice menu {m}" for m in await menus_using_extension(db, number)]
    users += [f"ring group {g}" for g in await groups_using_extension(db, number)]
    users += [f"queue {q}" for q in await queues_using_extension(db, number)]
    users += [f"{u} (voicemail)" for u in await destination_users(db, "voicemail", number)]
    users += await caller_rules.using(db, "extension", number)
    phone = await phones.phone_of_extension(db, number)
    if phone is not None:
        users.append(f"phone {phones.format_mac(phone)}")
    if users:
        raise AppError(409, "extension.in_use", f"Extension {number} is used by {', '.join(users)}")
    voicemail.purge_mailbox(request.app.state.settings.voicemail_dir, number)
    await db.delete(ext)
    audit(db, "extension.delete", actor=user, target=number, ip=client_ip(request))
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{number}/secret", response_model=SecretOut, summary="Reveal the SIP password (admin, audited)"
)
async def reveal_secret(number: Number, request: Request, db: Db, user: Secrets) -> SecretOut:
    ext = await _get(db, number)
    audit(db, "extension.reveal_secret", actor=user, target=number, ip=client_ip(request))
    await db.commit()
    return SecretOut(number=number, password=box(request).decrypt(ext.secret_enc))


@router.post(
    "/{number}/regenerate-secret",
    response_model=SecretOut,
    summary="Generate a new SIP password (admin, audited)",
)
async def regenerate_secret(
    number: Number,
    request: Request,
    db: Db,
    user: Secrets,
    length: Annotated[
        int,
        Query(
            ge=SHORT_SIP_PASSWORD_LENGTH,
            le=SIP_PASSWORD_LENGTH,
            description="Password length; 12 for older Cisco phones that refuse long ones",
        ),
    ] = SIP_PASSWORD_LENGTH,
) -> SecretOut:
    ext = await _get(db, number)
    password = new_sip_password(length)
    ext.secret_enc = box(request).encrypt(password)
    audit(
        db,
        "extension.regenerate_secret",
        actor=user,
        target=number,
        ip=client_ip(request),
        details={"length": length},
    )
    await db.commit()
    request_apply(request)
    return SecretOut(number=number, password=password)


@router.get(
    "/{number}/voicemail-pin",
    response_model=PinOut,
    summary="Reveal the voicemail PIN (admin, audited)",
)
async def reveal_voicemail_pin(number: Number, request: Request, db: Db, user: Secrets) -> PinOut:
    ext = await _get(db, number)
    if ext.voicemail_pin_enc is None:
        raise AppError(404, "extension.no_voicemail", f"Extension {number} has no voicemail PIN")
    audit(db, "extension.reveal_voicemail_pin", actor=user, target=number, ip=client_ip(request))
    await db.commit()
    return PinOut(number=number, pin=box(request).decrypt(ext.voicemail_pin_enc))


@router.post(
    "/{number}/regenerate-voicemail-pin",
    response_model=PinOut,
    summary="Generate a new voicemail PIN (admin, audited)",
)
async def regenerate_voicemail_pin(
    number: Number, request: Request, db: Db, user: Secrets
) -> PinOut:
    ext = await _get(db, number)
    pin = new_voicemail_pin(number)
    ext.voicemail_pin_enc = box(request).encrypt(pin)
    audit(
        db, "extension.regenerate_voicemail_pin", actor=user, target=number, ip=client_ip(request)
    )
    await db.commit()
    request_apply(request)
    return PinOut(number=number, pin=pin)

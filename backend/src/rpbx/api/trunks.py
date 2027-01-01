"""Trunks: connections to SIP providers (admin manages, operator reads without secrets)."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.crypto import SecretBox
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import Trunk, TrunkType, User
from rpbx.routes import validate_caller_id
from rpbx.trunks import (
    check_credentials,
    validate_codecs,
    validate_host,
    validate_label,
    validate_max_channels,
    validate_name,
    validate_password,
    validate_sip_user,
)

router = APIRouter(prefix="/trunks", tags=["trunks"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("trunks.view"))]
Admin = Annotated[User, Depends(require("trunks.manage"))]
Secrets = Annotated[User, Depends(require("trunks.secrets"))]
Name = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_-]{1,31}$")]


class TrunkOut(BaseModel):
    name: str
    label: str
    type: TrunkType
    host: str
    port: int
    transport: str
    username: str | None
    auth_username: str | None
    from_user: str | None
    from_domain: str | None
    codecs: list[str]
    caller_id: str | None
    max_channels: int | None
    enabled: bool
    has_password: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, t: Trunk) -> "TrunkOut":
        return cls(
            name=t.name,
            label=t.label,
            type=t.type,
            host=t.host,
            port=t.port,
            transport=t.transport,
            username=t.username,
            auth_username=t.auth_username,
            from_user=t.from_user,
            from_domain=t.from_domain,
            codecs=t.codecs.split(","),
            caller_id=t.caller_id,
            max_channels=t.max_channels,
            enabled=t.enabled,
            has_password=t.secret_enc is not None,
            created_at=t.created_at,
            updated_at=t.updated_at,
        )


class TrunkCreate(BaseModel):
    name: str = Field(max_length=32, examples=["provider1"])
    label: str = Field(max_length=200, examples=["Main provider"])
    type: TrunkType
    host: str = Field(max_length=253, examples=["sip.example.net"])
    port: int = Field(default=5060, ge=1, le=65535)
    transport: Literal["udp"] = "udp"
    username: str | None = Field(default=None, max_length=200)
    auth_username: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=200)
    from_user: str | None = Field(default=None, max_length=200)
    from_domain: str | None = Field(default=None, max_length=253)
    codecs: list[str] | None = Field(default=None, max_length=6)
    caller_id: str | None = Field(default=None, max_length=24, examples=["02155550000"])
    max_channels: int | None = None
    enabled: bool = True


class TrunkUpdate(BaseModel):
    """Only the fields sent are changed. Send `password: ""` to remove the password."""

    label: str | None = Field(default=None, max_length=200)
    type: TrunkType | None = None
    host: str | None = Field(default=None, max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=200)
    auth_username: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=200)
    from_user: str | None = Field(default=None, max_length=200)
    from_domain: str | None = Field(default=None, max_length=253)
    codecs: list[str] | None = Field(default=None, max_length=6)
    caller_id: str | None = Field(default=None, max_length=24)
    max_channels: int | None = None
    enabled: bool | None = None


class TrunkSecretOut(BaseModel):
    name: str
    password: str | None


def box(request: Request) -> SecretBox:
    return request.app.state.secret_box


async def _get(db: AsyncSession, name: str) -> Trunk:
    trunk = await db.scalar(select(Trunk).where(Trunk.name == name))
    if trunk is None:
        raise AppError(404, "trunk.not_found", f"Trunk {name} does not exist")
    return trunk


@router.get("", response_model=list[TrunkOut], summary="List trunks")
async def list_trunks(db: Db, _user: Viewer) -> list[TrunkOut]:
    rows = await db.scalars(select(Trunk).order_by(Trunk.name))
    return [TrunkOut.of(t) for t in rows]


@router.post(
    "",
    response_model=TrunkOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a trunk (admin)",
)
async def create_trunk(body: TrunkCreate, request: Request, db: Db, user: Admin) -> TrunkOut:
    name = validate_name(body.name)
    username = validate_sip_user(body.username, "username")
    password = validate_password(body.password) if body.password else None
    check_credentials(body.type, username, password is not None)
    trunk = Trunk(
        name=name,
        label=validate_label(body.label),
        type=body.type,
        host=validate_host(body.host),
        port=body.port,
        transport=body.transport,
        username=username,
        auth_username=validate_sip_user(body.auth_username, "auth_username"),
        secret_enc=box(request).encrypt(password) if password else None,
        from_user=validate_sip_user(body.from_user, "from_user"),
        from_domain=validate_host(body.from_domain) if body.from_domain else None,
        codecs=validate_codecs(body.codecs),
        caller_id=validate_caller_id(body.caller_id, "trunk.invalid_caller_id"),
        max_channels=validate_max_channels(body.max_channels),
        enabled=body.enabled,
    )
    if await db.scalar(select(Trunk.id).where(Trunk.name == name)):
        raise AppError(409, "trunk.exists", f"Trunk {name} already exists")
    db.add(trunk)
    audit(
        db,
        "trunk.create",
        actor=user,
        target=name,
        ip=client_ip(request),
        details={"type": body.type.value, "host": trunk.host},
    )
    await db.commit()
    request_apply(request)
    await db.refresh(trunk)
    return TrunkOut.of(trunk)


@router.get("/{name}", response_model=TrunkOut, summary="Get one trunk")
async def get_trunk(name: Name, db: Db, _user: Viewer) -> TrunkOut:
    return TrunkOut.of(await _get(db, name))


@router.patch("/{name}", response_model=TrunkOut, summary="Update a trunk (admin)")
async def update_trunk(
    name: Name, body: TrunkUpdate, request: Request, db: Db, user: Admin
) -> TrunkOut:
    trunk = await _get(db, name)
    sent = body.model_fields_set
    changed: list[str] = []

    def set_(field: str, value) -> None:
        if getattr(trunk, field) != value:
            setattr(trunk, field, value)
            changed.append(field)

    before = (trunk.host, trunk.port)
    if "label" in sent and body.label is not None:
        set_("label", validate_label(body.label))
    if "type" in sent and body.type is not None:
        set_("type", body.type)
    if "host" in sent and body.host is not None:
        set_("host", validate_host(body.host))
    if "port" in sent and body.port is not None:
        set_("port", body.port)
    if "username" in sent:
        set_("username", validate_sip_user(body.username, "username"))
    if "auth_username" in sent:
        set_("auth_username", validate_sip_user(body.auth_username, "auth_username"))
    if "from_user" in sent:
        set_("from_user", validate_sip_user(body.from_user, "from_user"))
    if "from_domain" in sent:
        set_("from_domain", validate_host(body.from_domain) if body.from_domain else None)
    if "codecs" in sent:
        set_("codecs", validate_codecs(body.codecs))
    if "caller_id" in sent:
        set_("caller_id", validate_caller_id(body.caller_id, "trunk.invalid_caller_id"))
    if "max_channels" in sent:
        set_("max_channels", validate_max_channels(body.max_channels))
    if "enabled" in sent and body.enabled is not None:
        set_("enabled", body.enabled)
    if (
        (trunk.host, trunk.port) != before
        and trunk.secret_enc is not None
        and "password" not in sent
    ):
        # The saved password would go to another server: type it again, or have the right to see it.
        need(user, "trunks.secrets")
    if "password" in sent:
        trunk.secret_enc = (
            box(request).encrypt(validate_password(body.password)) if body.password else None
        )
        changed.append("password")
    check_credentials(trunk.type, trunk.username, trunk.secret_enc is not None)

    if changed:
        audit(
            db,
            "trunk.update",
            actor=user,
            target=name,
            ip=client_ip(request),
            details={"fields": changed},
        )
        await db.commit()
        request_apply(request)
        await db.refresh(trunk)
    return TrunkOut.of(trunk)


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a trunk (admin)")
async def delete_trunk(name: Name, request: Request, db: Db, user: Admin) -> Response:
    trunk = await _get(db, name)
    await db.delete(trunk)
    audit(db, "trunk.delete", actor=user, target=name, ip=client_ip(request))
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{name}/secret",
    response_model=TrunkSecretOut,
    summary="Reveal the trunk password (admin, audited)",
)
async def reveal_secret(name: Name, request: Request, db: Db, user: Secrets) -> TrunkSecretOut:
    trunk = await _get(db, name)
    audit(db, "trunk.reveal_secret", actor=user, target=name, ip=client_ip(request))
    await db.commit()
    password = box(request).decrypt(trunk.secret_enc) if trunk.secret_enc else None
    return TrunkSecretOut(name=name, password=password)

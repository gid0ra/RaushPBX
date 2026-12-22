"""Network settings: the public address for NAT (admin changes, viewer reads)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import AppSetting, User
from rpbx.network import (
    PUBLIC_ADDRESS_KEY,
    detect_public_address,
    public_address,
    validate_public_address,
)

router = APIRouter(prefix="/settings/network", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]


class NetworkSettings(BaseModel):
    public_address: str | None = Field(
        default=None,
        max_length=45,
        description="Public IPv4 address announced to providers when the server is behind NAT; "
        "empty = no NAT",
    )


class DetectedAddress(BaseModel):
    address: str


@router.get("", response_model=NetworkSettings, summary="Network settings")
async def get_network(db: Db, _user: Viewer) -> NetworkSettings:
    return NetworkSettings(public_address=await public_address(db))


@router.put("", response_model=NetworkSettings, summary="Change network settings (admin)")
async def put_network(
    body: NetworkSettings, request: Request, db: Db, user: Admin
) -> NetworkSettings:
    value = validate_public_address(body.public_address)
    old = await public_address(db)
    if value != old:
        row = await db.get(AppSetting, PUBLIC_ADDRESS_KEY)
        if value is None:
            if row is not None:
                await db.delete(row)
        elif row is None:
            db.add(AppSetting(key=PUBLIC_ADDRESS_KEY, value=value))
        else:
            row.value = value
        audit(
            db,
            "settings.update",
            actor=user,
            target="network",
            ip=client_ip(request),
            details={"public_address": {"from": old, "to": value}},
        )
        await db.commit()
        request_apply(request)
    return NetworkSettings(public_address=value)


@router.post(
    "/detect",
    response_model=DetectedAddress,
    summary="Find the public address with a STUN server (admin); nothing is saved",
)
async def detect(request: Request, _user: Admin) -> DetectedAddress:
    server = request.app.state.settings.stun_server
    address = await detect_public_address(server)
    if address is None:
        raise AppError(502, "network.detect_failed", f"No answer from the STUN server {server}")
    return DetectedAddress(address=address)

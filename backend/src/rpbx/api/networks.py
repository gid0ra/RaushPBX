"""Phone networks and panel management networks (admin changes, viewer reads)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import networks
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User

router = APIRouter(prefix="/settings/networks", tags=["settings"])
access_router = APIRouter(tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("settings.view"))]
Admin = Annotated[User, Depends(require("system.network"))]
Subnets = Annotated[list[Annotated[str, Field(max_length=64)]], Field(max_length=64)]


class NetworksIn(BaseModel):
    phone: Subnets = Field(description="IPv4 subnets phones may use the PBX from")
    management: Subnets = Field(description="IPv4 subnets the panel may be opened from")


class PendingOut(BaseModel):
    id: str = Field(description="Send this to /confirm to keep the change")
    management: list[str]
    seconds_left: int


class NetworksOut(BaseModel):
    phone: list[str]
    management: list[str] = Field(description="The confirmed list")
    pending: PendingOut | None = Field(
        description="A new management list in force now that goes back unless it is confirmed"
    )
    your_address: str | None = Field(
        description="The address you come from; null on the server itself or through a tunnel"
    )
    pbx_address: str | None = Field(
        description="The PBX's address given to phones; null when it has none in a phone network"
    )


class ConfirmIn(BaseModel):
    id: str = Field(max_length=64)


async def management_gate(request: Request, db: Db) -> None:
    """Every panel request: only from a management network, or from the server itself."""
    address = client_ip(request)
    if networks.is_local(address):
        return
    allowed = await networks.management_networks(db, request.app.state.settings)
    if not networks.contains(allowed, address):
        raise AppError(403, "network.address_not_allowed", "The panel is not open to your address")


@access_router.get(
    "/access",
    status_code=204,
    summary="May this address open the panel? (asked by the panel's web server)",
)
async def access() -> None:
    """The answer is in management_gate, which every router gets."""


async def _state(request: Request, db: AsyncSession) -> NetworksOut:
    settings = request.app.state.settings
    pending = await networks.stored_pending(db)
    address = client_ip(request)
    return NetworksOut(
        phone=networks.as_strings(await networks.phone_networks(db, settings)),
        management=networks.as_strings(await networks.confirmed_management_networks(db, settings)),
        pending=(
            PendingOut(
                id=pending.id,
                management=networks.as_strings(pending.networks),
                seconds_left=pending.seconds_left,
            )
            if pending is not None and pending.active
            else None
        ),
        your_address=None if networks.is_local(address) else address,
        pbx_address=await networks.pbx_address(db, settings),
    )


@router.get("", response_model=NetworksOut, summary="Phone and management networks")
async def get_networks(request: Request, db: Db, _user: Viewer) -> NetworksOut:
    return await _state(request, db)


@router.put(
    "",
    response_model=NetworksOut,
    summary="Change the networks (admin); a management change must then be confirmed",
)
async def put_networks(body: NetworksIn, request: Request, db: Db, user: Admin) -> NetworksOut:
    settings = request.app.state.settings
    phone = networks.parse_networks(body.phone)
    management = networks.parse_networks(body.management)
    address = client_ip(request)
    if not networks.is_local(address) and not networks.contains(management, address):
        raise AppError(
            409,
            "network.would_lock_out",
            f"Your own address {address} is not in the management networks",
        )
    await networks.lock(db)
    old_phone = await networks.phone_networks(db, settings)
    old_management = await networks.confirmed_management_networks(db, settings)
    details = {}
    if phone != old_phone:
        await networks.store(db, networks.PHONE_KEY, networks.as_strings(phone))
        details["phone"] = {
            "from": networks.as_strings(old_phone),
            "to": networks.as_strings(phone),
        }
    if management != old_management:
        await networks.start_trial(db, management)
        details["management_trial"] = {
            "from": networks.as_strings(old_management),
            "to": networks.as_strings(management),
        }
    else:
        await networks.store(db, networks.PENDING_KEY, None)
    if details:
        audit(db, "settings.update", actor=user, target="network", ip=address, details=details)
    await db.commit()
    if "phone" in details:
        request_apply(request)
    return await _state(request, db)


@router.post(
    "/confirm", response_model=NetworksOut, summary="Keep the new management networks (admin)"
)
async def confirm(body: ConfirmIn, request: Request, db: Db, user: Admin) -> NetworksOut:
    await networks.lock(db)
    pending = await networks.stored_pending(db)
    if pending is None or not pending.active or pending.id != body.id:
        raise AppError(
            409, "network.confirm_expired", "This change went back already; save it again"
        )
    await networks.store(db, networks.MANAGEMENT_KEY, networks.as_strings(pending.networks))
    await networks.store(db, networks.PENDING_KEY, None)
    audit(
        db,
        "settings.management_networks_confirmed",
        actor=user,
        target="network",
        ip=client_ip(request),
        details={"networks": networks.as_strings(pending.networks)},
    )
    await db.commit()
    return await _state(request, db)


@router.post(
    "/revert", response_model=NetworksOut, summary="Go back to the confirmed networks now (admin)"
)
async def revert(request: Request, db: Db, user: Admin) -> NetworksOut:
    await networks.lock(db)
    pending = await networks.stored_pending(db)
    if pending is not None:
        await networks.store(db, networks.PENDING_KEY, None)
        audit(
            db,
            "settings.management_networks_reverted",
            actor=user,
            target="network",
            ip=client_ip(request),
            details={"networks": networks.as_strings(pending.networks), "reason": "admin"},
        )
        await db.commit()
    return await _state(request, db)

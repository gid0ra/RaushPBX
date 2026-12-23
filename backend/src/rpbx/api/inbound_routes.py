"""Inbound routes: where calls to a number go (admin manages, operator reads).

A destination is an extension, a voice menu or hang up. Up to v0.3 a route had only an
extension: ``extension`` is still accepted and shown (empty for other destinations).
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import menus
from rpbx.api.asterisk import request_apply
from rpbx.api.menus import Destination
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import InboundRoute, User
from rpbx.routes import validate_did
from rpbx.trunks import validate_label

router = APIRouter(prefix="/inbound-routes", tags=["inbound routes"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]
Did = Annotated[str, Path(pattern=r"^\+?[0-9]{1,31}$")]


class InboundOut(BaseModel):
    did: str
    label: str
    destination: Destination
    extension: str | None = Field(description="The destination's extension; empty for others")
    enabled: bool
    created_at: datetime
    updated_at: datetime


class InboundCreate(BaseModel):
    """Give ``destination``, or (as up to v0.3) ``extension``."""

    did: str = Field(max_length=40, examples=["02155550000"])
    label: str = Field(max_length=200, examples=["Main number"])
    destination: Destination | None = None
    extension: str | None = Field(default=None, max_length=8, examples=["1001"])
    enabled: bool = True


class InboundUpdate(BaseModel):
    """Only the fields sent are changed."""

    label: str | None = Field(default=None, max_length=200)
    destination: Destination | None = None
    extension: str | None = Field(default=None, max_length=8)
    enabled: bool | None = None


def _out(route: InboundRoute) -> InboundOut:
    dest = route.destination
    return InboundOut(
        did=route.did,
        label=route.label,
        destination=Destination(**dest),
        extension=dest.get("target") if dest.get("type") == "extension" else None,
        enabled=route.enabled,
        created_at=route.created_at,
        updated_at=route.updated_at,
    )


async def _get(db: AsyncSession, did: str) -> InboundRoute:
    route = await db.scalar(select(InboundRoute).where(InboundRoute.did == did))
    if route is None:
        raise AppError(404, "inbound.not_found", f"No inbound route for {did}")
    return route


async def _destination(
    db: AsyncSession, dest: Destination | None, extension: str | None
) -> dict[str, str] | None:
    """The checked destination from the request, or None when neither field was sent."""
    if dest is not None:
        value = dest.model_dump()
    elif extension is not None:
        value = {"type": "extension", "target": extension}
    else:
        return None
    clean = menus.clean_destination(value, allow_repeat=False)
    await menus.check_destination(db, clean)
    return clean


@router.get("", response_model=list[InboundOut], summary="List inbound routes")
async def list_routes(db: Db, _user: Viewer) -> list[InboundOut]:
    return [_out(r) for r in await db.scalars(select(InboundRoute).order_by(InboundRoute.did))]


@router.post(
    "",
    response_model=InboundOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an inbound route (admin)",
)
async def create_route(body: InboundCreate, request: Request, db: Db, user: Admin) -> InboundOut:
    did = validate_did(body.did)
    label = validate_label(body.label)
    dest = await _destination(db, body.destination, body.extension)
    if dest is None:
        raise AppError(422, "destination.invalid", "Destination: extension, menu or hang up")
    route = InboundRoute(did=did, label=label, destination=dest, enabled=body.enabled)
    if await db.scalar(select(InboundRoute.id).where(InboundRoute.did == did)):
        raise AppError(409, "inbound.exists", f"An inbound route for {did} already exists")
    db.add(route)
    audit(
        db,
        "inbound.create",
        actor=user,
        target=did,
        ip=client_ip(request),
        details={"destination": dest},
    )
    await db.commit()
    request_apply(request)
    await db.refresh(route)
    return _out(route)


@router.get("/{did}", response_model=InboundOut, summary="Get one inbound route")
async def get_route(did: Did, db: Db, _user: Viewer) -> InboundOut:
    return _out(await _get(db, did))


@router.patch("/{did}", response_model=InboundOut, summary="Update an inbound route (admin)")
async def update_route(
    did: Did, body: InboundUpdate, request: Request, db: Db, user: Admin
) -> InboundOut:
    route = await _get(db, did)
    changed: dict[str, object] = {}
    if body.label is not None:
        route.label = validate_label(body.label)
        changed["label"] = route.label
    dest = await _destination(db, body.destination, body.extension)
    if dest is not None and dest != route.destination:
        route.destination = dest
        changed["destination"] = dest
    if body.enabled is not None:
        route.enabled = body.enabled
        changed["enabled"] = body.enabled
    if changed:
        audit(db, "inbound.update", actor=user, target=did, ip=client_ip(request), details=changed)
        await db.commit()
        request_apply(request)
        await db.refresh(route)
    return _out(route)


@router.delete(
    "/{did}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an inbound route (admin)"
)
async def delete_route(did: Did, request: Request, db: Db, user: Admin) -> Response:
    route = await _get(db, did)
    await db.delete(route)
    audit(db, "inbound.delete", actor=user, target=did, ip=client_ip(request))
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

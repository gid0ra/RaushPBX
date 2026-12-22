"""Inbound routes: which extension gets calls to a number (admin manages, operator reads)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import Extension, InboundRoute, User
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
    extension: str
    enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class InboundCreate(BaseModel):
    did: str = Field(max_length=40, examples=["02155550000"])
    label: str = Field(max_length=200, examples=["Main number"])
    extension: str = Field(max_length=8, examples=["1001"])
    enabled: bool = True


class InboundUpdate(BaseModel):
    """Only the fields sent are changed."""

    label: str | None = Field(default=None, max_length=200)
    extension: str | None = Field(default=None, max_length=8)
    enabled: bool | None = None


async def _get(db: AsyncSession, did: str) -> InboundRoute:
    route = await db.scalar(select(InboundRoute).where(InboundRoute.did == did))
    if route is None:
        raise AppError(404, "inbound.not_found", f"No inbound route for {did}")
    return route


async def _extension(db: AsyncSession, number: str) -> str:
    number = number.strip()
    if not await db.scalar(select(Extension.id).where(Extension.number == number)):
        raise AppError(422, "inbound.unknown_extension", f"Extension {number} does not exist")
    return number


@router.get("", response_model=list[InboundOut], summary="List inbound routes")
async def list_routes(db: Db, _user: Viewer) -> list[InboundRoute]:
    return list(await db.scalars(select(InboundRoute).order_by(InboundRoute.did)))


@router.post(
    "",
    response_model=InboundOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an inbound route (admin)",
)
async def create_route(body: InboundCreate, request: Request, db: Db, user: Admin) -> InboundRoute:
    did = validate_did(body.did)
    route = InboundRoute(
        did=did,
        label=validate_label(body.label),
        extension=await _extension(db, body.extension),
        enabled=body.enabled,
    )
    if await db.scalar(select(InboundRoute.id).where(InboundRoute.did == did)):
        raise AppError(409, "inbound.exists", f"An inbound route for {did} already exists")
    db.add(route)
    audit(
        db,
        "inbound.create",
        actor=user,
        target=did,
        ip=client_ip(request),
        details={"extension": route.extension},
    )
    await db.commit()
    request_apply(request)
    await db.refresh(route)
    return route


@router.get("/{did}", response_model=InboundOut, summary="Get one inbound route")
async def get_route(did: Did, db: Db, _user: Viewer) -> InboundRoute:
    return await _get(db, did)


@router.patch("/{did}", response_model=InboundOut, summary="Update an inbound route (admin)")
async def update_route(
    did: Did, body: InboundUpdate, request: Request, db: Db, user: Admin
) -> InboundRoute:
    route = await _get(db, did)
    changed: dict[str, object] = {}
    if body.label is not None:
        route.label = validate_label(body.label)
        changed["label"] = route.label
    if body.extension is not None:
        route.extension = await _extension(db, body.extension)
        changed["extension"] = route.extension
    if body.enabled is not None:
        route.enabled = body.enabled
        changed["enabled"] = body.enabled
    if changed:
        audit(db, "inbound.update", actor=user, target=did, ip=client_ip(request), details=changed)
        await db.commit()
        request_apply(request)
        await db.refresh(route)
    return route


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

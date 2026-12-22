"""Outbound routes: which trunks carry calls to outside numbers (admin manages, operator reads)."""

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
from rpbx.models import OutboundRoute, OutboundRouteTrunk, Trunk, User
from rpbx.routes import validate_name, validate_patterns, validate_trunk_list
from rpbx.trunks import validate_label

router = APIRouter(prefix="/outbound-routes", tags=["outbound routes"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]
Name = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_-]{1,31}$")]


class Pattern(BaseModel):
    prefix: str = Field(default="", max_length=10, examples=["9"])
    match: str = Field(max_length=200, examples=["X."])
    prepend: str = Field(default="", max_length=16, examples=[""])


class RouteOut(BaseModel):
    name: str
    label: str
    position: int
    patterns: list[Pattern]
    trunks: list[str]
    enabled: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, r: OutboundRoute) -> "RouteOut":
        return cls(
            name=r.name,
            label=r.label,
            position=r.position,
            patterns=[Pattern(**p) for p in r.patterns],
            trunks=[rt.trunk.name for rt in r.trunks],
            enabled=r.enabled,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )


class RouteCreate(BaseModel):
    name: str = Field(max_length=32, examples=["outside"])
    label: str = Field(max_length=200, examples=["Outside calls"])
    position: int = Field(default=100, ge=0, le=10000)
    patterns: list[Pattern] = Field(max_length=50)
    trunks: list[str] = Field(max_length=20, description="Trunk ids, tried in this order")
    enabled: bool = True


class RouteUpdate(BaseModel):
    """Only the fields sent are changed."""

    label: str | None = Field(default=None, max_length=200)
    position: int | None = Field(default=None, ge=0, le=10000)
    patterns: list[Pattern] | None = Field(default=None, max_length=50)
    trunks: list[str] | None = Field(default=None, max_length=20)
    enabled: bool | None = None


async def _get(db: AsyncSession, name: str) -> OutboundRoute:
    route = await db.scalar(select(OutboundRoute).where(OutboundRoute.name == name))
    if route is None:
        raise AppError(404, "route.not_found", f"Route {name} does not exist")
    return route


async def _route_trunks(db: AsyncSession, names: list[str]) -> list[OutboundRouteTrunk]:
    names = validate_trunk_list(names)
    found = {t.name: t for t in await db.scalars(select(Trunk).where(Trunk.name.in_(names)))}
    missing = [n for n in names if n not in found]
    if missing:
        raise AppError(422, "route.unknown_trunk", f"Unknown trunk: {', '.join(missing)}")
    return [OutboundRouteTrunk(trunk=found[n], position=i) for i, n in enumerate(names)]


def _patterns(patterns: list[Pattern]) -> list[dict[str, str]]:
    return validate_patterns([p.model_dump() for p in patterns])


async def _all(db: AsyncSession) -> list[OutboundRoute]:
    rows = await db.scalars(
        select(OutboundRoute).order_by(OutboundRoute.position, OutboundRoute.id)
    )
    return list(rows)


@router.get("", response_model=list[RouteOut], summary="List outbound routes in the order used")
async def list_routes(db: Db, _user: Viewer) -> list[RouteOut]:
    return [RouteOut.of(r) for r in await _all(db)]


@router.post(
    "",
    response_model=RouteOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an outbound route (admin)",
)
async def create_route(body: RouteCreate, request: Request, db: Db, user: Admin) -> RouteOut:
    name = validate_name(body.name)
    route = OutboundRoute(
        name=name,
        label=validate_label(body.label),
        position=body.position,
        patterns=_patterns(body.patterns),
        enabled=body.enabled,
    )
    route.trunks = await _route_trunks(db, body.trunks)
    if await db.scalar(select(OutboundRoute.id).where(OutboundRoute.name == name)):
        raise AppError(409, "route.exists", f"Route {name} already exists")
    db.add(route)
    audit(
        db,
        "route.create",
        actor=user,
        target=name,
        ip=client_ip(request),
        details={"patterns": route.patterns, "trunks": body.trunks},
    )
    await db.commit()
    request_apply(request)
    return RouteOut.of(await _get(db, name))


@router.get("/{name}", response_model=RouteOut, summary="Get one outbound route")
async def get_route(name: Name, db: Db, _user: Viewer) -> RouteOut:
    return RouteOut.of(await _get(db, name))


@router.patch("/{name}", response_model=RouteOut, summary="Update an outbound route (admin)")
async def update_route(
    name: Name, body: RouteUpdate, request: Request, db: Db, user: Admin
) -> RouteOut:
    route = await _get(db, name)
    sent = body.model_fields_set
    changed: dict[str, object] = {}
    if "label" in sent and body.label is not None:
        route.label = validate_label(body.label)
        changed["label"] = route.label
    if "position" in sent and body.position is not None:
        route.position = body.position
        changed["position"] = body.position
    if "patterns" in sent and body.patterns is not None:
        route.patterns = _patterns(body.patterns)
        changed["patterns"] = route.patterns
    if "enabled" in sent and body.enabled is not None:
        route.enabled = body.enabled
        changed["enabled"] = body.enabled
    if "trunks" in sent and body.trunks is not None:
        new = await _route_trunks(db, body.trunks)
        route.trunks.clear()
        await db.flush()  # delete the old rows before inserting rows with the same keys
        route.trunks.extend(new)
        changed["trunks"] = body.trunks
    if changed:
        audit(
            db,
            "route.update",
            actor=user,
            target=name,
            ip=client_ip(request),
            details=changed,
        )
        await db.commit()
        request_apply(request)
        db.expire_all()
    return RouteOut.of(await _get(db, name))


@router.delete(
    "/{name}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an outbound route (admin)"
)
async def delete_route(name: Name, request: Request, db: Db, user: Admin) -> Response:
    route = await _get(db, name)
    await db.delete(route)
    audit(db, "route.delete", actor=user, target=name, ip=client_ip(request))
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

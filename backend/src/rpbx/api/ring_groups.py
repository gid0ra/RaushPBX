"""Ring groups: admin manages, operator reads."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import callers, menus, ring_groups
from rpbx.api.asterisk import request_apply
from rpbx.api.menus import Destination
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import Menu, RingGroup, User
from rpbx.trunks import validate_label

router = APIRouter(prefix="/ring-groups", tags=["ring groups"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("groups.view"))]
Admin = Annotated[User, Depends(require("groups.manage"))]
Number = Annotated[str, Path(pattern=r"^[0-9]{1,8}$")]


class GroupIn(BaseModel):
    name: str = Field(max_length=200, examples=["Sales"])
    members: list[str] = Field(max_length=50, description="Extension numbers in ring order")
    strategy: Literal["ringall", "hunt"] = Field(
        default="ringall", description="ringall: all at once; hunt: one after another"
    )
    ring_time: int = Field(
        default=20, description="Seconds: for all together (ringall) or each member (hunt)"
    )
    fallback: Destination = Field(
        default_factory=lambda: Destination(type="hangup"),
        description="When nobody answers",
    )


class GroupCreate(GroupIn):
    number: str = Field(max_length=8, examples=["2100"])


class GroupOut(GroupCreate):
    created_at: datetime
    updated_at: datetime


def _out(g: RingGroup) -> GroupOut:
    return GroupOut(
        number=g.number,
        name=g.name,
        members=list(g.members),
        strategy=g.strategy,  # type: ignore[arg-type]
        ring_time=g.ring_time,
        fallback=Destination(**g.fallback),
        created_at=g.created_at,
        updated_at=g.updated_at,
    )


async def _get(db: AsyncSession, number: str) -> RingGroup:
    group = await db.scalar(select(RingGroup).where(RingGroup.number == number))
    if group is None:
        raise AppError(404, "group.not_found", f"Ring group {number} not found")
    return group


async def _apply_body(db: AsyncSession, group: RingGroup, body: GroupIn) -> dict:
    fallback = menus.clean_destination(body.fallback.model_dump(), allow_repeat=False)
    if fallback == {"type": "group", "target": group.number}:
        raise AppError(422, "group.fallback_self", "A ring group cannot fall back to itself")
    await menus.check_destination(db, fallback)
    group.name = validate_label(body.name)
    group.members = await ring_groups.clean_members(db, body.members)
    group.strategy = ring_groups.validate_strategy(body.strategy)
    group.ring_time = ring_groups.validate_ring_time(body.ring_time)
    group.fallback = fallback
    return {
        "name": group.name,
        "members": group.members,
        "strategy": group.strategy,
        "ring_time": group.ring_time,
        "fallback": fallback,
    }


@router.get("", response_model=list[GroupOut], summary="List ring groups")
async def list_groups(db: Db, _user: Viewer) -> list[GroupOut]:
    return [_out(g) for g in await db.scalars(select(RingGroup).order_by(RingGroup.number))]


@router.post(
    "",
    response_model=GroupOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a ring group (admin)",
)
async def create_group(body: GroupCreate, request: Request, db: Db, user: Admin) -> GroupOut:
    number = ring_groups.validate_number(body.number)
    if await db.scalar(select(RingGroup.id).where(RingGroup.number == number)) or await db.scalar(
        select(Menu.id).where(Menu.number == number)
    ):
        raise AppError(409, "group.exists", f"{number} is already used")
    group = RingGroup(number=number)
    details = await _apply_body(db, group, body)
    db.add(group)
    audit(db, "group.create", actor=user, target=f"group:{number}", ip=client_ip(request),
          details=details)  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(group)
    return _out(group)


@router.get("/{number}", response_model=GroupOut, summary="One ring group")
async def get_group(number: Number, db: Db, _user: Viewer) -> GroupOut:
    return _out(await _get(db, number))


@router.put("/{number}", response_model=GroupOut, summary="Change a ring group (admin)")
async def update_group(
    number: Number, body: GroupIn, request: Request, db: Db, user: Admin
) -> GroupOut:
    group = await _get(db, number)
    before = set(group.members)
    details = await _apply_body(db, group, body)
    # New members get the right to call the extensions whose rule names this group.
    added = not before.issuperset(group.members)
    if added and (opened := await callers.using(db, "group", number)):
        need(user, "extensions.manage")
        details["opened"] = opened
    audit(db, "group.update", actor=user, target=f"group:{number}", ip=client_ip(request),
          details=details)  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(group)
    return _out(group)


@router.delete(
    "/{number}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a ring group (admin); refused while something sends calls to it",
)
async def delete_group(number: Number, request: Request, db: Db, user: Admin) -> Response:
    group = await _get(db, number)
    users = await ring_groups.destination_users(db, "group", number, skip_group=number)
    users += await callers.using(db, "group", number)
    if users:
        raise AppError(409, "group.in_use", f"Ring group {number} is used by {', '.join(users)}")
    await db.delete(group)
    audit(db, "group.delete", actor=user, target=f"group:{number}", ip=client_ip(request))
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

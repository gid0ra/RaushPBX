"""Office hours (schedules): admin manages, operator reads."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import schedules
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.call_settings import pbx_timezone
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import InboundRoute, Schedule, User
from rpbx.trunks import validate_label

router = APIRouter(prefix="/schedules", tags=["office hours"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]
Day = Literal["sun", "mon", "tue", "wed", "thu", "fri", "sat"]


class TimeRange(BaseModel):
    days: list[Day] = Field(examples=[["sat", "sun", "mon", "tue", "wed"]])
    start: str = Field(examples=["08:00"])
    end: str = Field(examples=["16:00"], description="Not included; may be 24:00")


class Holiday(BaseModel):
    date: str = Field(examples=["2027-03-21"])
    label: str = Field(default="", max_length=200)


class ScheduleIn(BaseModel):
    name: str = Field(max_length=200, examples=["Office"])
    ranges: list[TimeRange] = Field(default_factory=list, max_length=schedules.MAX_RANGES)
    holidays: list[Holiday] = Field(default_factory=list, max_length=schedules.MAX_HOLIDAYS)


class ScheduleOut(ScheduleIn):
    id: int
    open_now: bool = Field(description="Open at this moment, in the PBX time zone")
    timezone: str
    created_at: datetime
    updated_at: datetime


def _out(s: Schedule, tz: str) -> ScheduleOut:
    return ScheduleOut(
        id=s.id,
        name=s.name,
        ranges=[TimeRange(**r) for r in s.ranges],
        holidays=[Holiday(**h) for h in s.holidays],
        open_now=schedules.is_open(s.ranges, s.holidays, tz),
        timezone=tz,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )


async def _get(db: AsyncSession, schedule_id: int) -> Schedule:
    s = await db.get(Schedule, schedule_id)
    if s is None:
        raise AppError(404, "schedule.not_found", "Office hours not found")
    return s


async def _fill(db: AsyncSession, s: Schedule, body: ScheduleIn) -> None:
    name = validate_label(body.name)
    other = await db.scalar(select(Schedule.id).where(Schedule.name == name))
    if other is not None and other != s.id:
        raise AppError(409, "schedule.exists", f"Office hours named {name} already exist")
    s.name = name
    s.ranges = schedules.clean_ranges([r.model_dump() for r in body.ranges])
    s.holidays = schedules.clean_holidays([h.model_dump() for h in body.holidays])


@router.get("", response_model=list[ScheduleOut], summary="List office hours")
async def list_schedules(db: Db, _user: Viewer) -> list[ScheduleOut]:
    tz = await pbx_timezone(db)
    return [_out(s, tz) for s in await db.scalars(select(Schedule).order_by(Schedule.name))]


@router.post(
    "",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create office hours (admin)",
)
async def create_schedule(body: ScheduleIn, request: Request, db: Db, user: Admin) -> ScheduleOut:
    s = Schedule()
    await _fill(db, s, body)
    db.add(s)
    await db.flush()
    audit(db, "schedule.create", actor=user, target=f"schedule:{s.id}", ip=client_ip(request),
          details={"name": s.name, "ranges": s.ranges, "holidays": len(s.holidays)})  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(s)
    return _out(s, await pbx_timezone(db))


@router.get("/{schedule_id}", response_model=ScheduleOut, summary="One set of office hours")
async def get_schedule(schedule_id: int, db: Db, _user: Viewer) -> ScheduleOut:
    return _out(await _get(db, schedule_id), await pbx_timezone(db))


@router.put("/{schedule_id}", response_model=ScheduleOut, summary="Change office hours (admin)")
async def update_schedule(
    schedule_id: int, body: ScheduleIn, request: Request, db: Db, user: Admin
) -> ScheduleOut:
    s = await _get(db, schedule_id)
    await _fill(db, s, body)
    audit(db, "schedule.update", actor=user, target=f"schedule:{s.id}", ip=client_ip(request),
          details={"name": s.name, "ranges": s.ranges, "holidays": len(s.holidays)})  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(s)
    return _out(s, await pbx_timezone(db))


@router.delete(
    "/{schedule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete office hours (admin); refused while an inbound route uses them",
)
async def delete_schedule(schedule_id: int, request: Request, db: Db, user: Admin) -> Response:
    s = await _get(db, schedule_id)
    dids = sorted(
        await db.scalars(select(InboundRoute.did).where(InboundRoute.schedule_id == s.id))
    )
    if dids:
        raise AppError(
            409,
            "schedule.in_use",
            f"These office hours are used by inbound route {', '.join(dids)}",
        )
    await db.delete(s)
    audit(db, "schedule.delete", actor=user, target=f"schedule:{s.id}", ip=client_ip(request),
          details={"name": s.name})  # fmt: skip
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

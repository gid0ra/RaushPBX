"""Call records: list with filters and paging, CSV export, summary (viewer reads), and the
retention setting (admin changes)."""

from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from rpbx import call_records as cr
from rpbx import csv_io, excel
from rpbx.api.reports import Language, excel_response
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.call_settings import pbx_timezone
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import AppSetting, User

router = APIRouter(prefix="/cdr", tags=["call records"])
settings_router = APIRouter(prefix="/settings/call-records", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("reports.view"))]
Admin = Annotated[User, Depends(require("system.manage"))]

EXPORT_LIMIT = 100_000
Direction = Literal["internal", "outbound", "inbound"]
Result = Literal[
    "answered",
    "no-answer",
    "busy",
    "failed",
    "voicemail",
    "service",
    "unknown",
    "denied",
    "limit",
    "no-route",
    "invalid",
]


async def call_filter(
    db: Db,
    start_from: Annotated[
        datetime | None, Query(alias="from", description="Calls that started at or after (ISO)")
    ] = None,
    start_to: Annotated[
        datetime | None, Query(alias="to", description="Calls that started before (ISO)")
    ] = None,
    first_day: Annotated[
        date | None, Query(description="First day, in the PBX's time zone; wins over from")
    ] = None,
    last_day: Annotated[
        date | None, Query(description="Last day (included), in the PBX's time zone; wins over to")
    ] = None,
    extension: Annotated[str | None, Query(pattern=r"^[0-9]{1,8}$")] = None,
    number: Annotated[
        str | None, Query(pattern=r"^\+?[0-9]{1,32}$", description="Part of either number")
    ] = None,
    direction: Direction | None = None,
    result: Result | None = None,
    menu: Annotated[
        str | None,
        Query(pattern=r"^[0-9]{1,8}$", description="Calls that passed this voice menu"),
    ] = None,
) -> cr.CallFilter:
    for day in (first_day, last_day):
        # The ends of the calendar would leave the range of datetime in some time zones.
        if day and not date(2000, 1, 1) <= day <= date(2999, 12, 31):
            raise AppError(422, "report.invalid_period", "Days from 2000 to 2999 only")
    if first_day or last_day:
        zone = ZoneInfo(await pbx_timezone(db))
        if first_day:
            start_from = datetime.combine(first_day, time.min, zone)
        if last_day:
            start_to = datetime.combine(last_day + timedelta(days=1), time.min, zone)
    return cr.CallFilter(start_from, start_to, extension, number, direction, result, menu)


Filter = Annotated[cr.CallFilter, Depends(call_filter)]


class MenuStepOut(BaseModel):
    number: str = Field(description="Voice menu number")
    keys: list[str] = Field(description='Keys pressed there; "-" = no valid key, fallback used')


class CallOut(BaseModel):
    id: int
    start: datetime | None
    answer: datetime | None
    end: datetime | None
    duration: int = Field(description="Seconds from start to end")
    talk: int = Field(description="Seconds from pick-up to end; 0 when nobody took the call")
    direction: Direction
    from_number: str
    to_number: str
    extension: str
    trunk: str = Field(description="Trunk id (outbound and inbound calls)")
    result: Result
    records: int = Field(description="Call records of this call (e.g. one per trunk tried)")
    menus: list[MenuStepOut] = Field(description="Voice menus the call passed, in order")


class CallPage(BaseModel):
    items: list[CallOut]
    total: int
    page: int
    page_size: int


class CallSummary(BaseModel):
    total: int = Field(description="Without calls to the PBX itself (service)")
    answered: int
    inbound: int
    outbound: int
    internal: int
    inbound_missed: int = Field(description="Incoming calls no person took (without unknown)")
    unknown: int = Field(description="Taken by the PBX; not known whether a person answered")
    service: int = Field(description="Calls to the PBX itself: 600, *97, *77")


class CallRecordSettings(BaseModel):
    retention_days: int = Field(
        description=f"Records older than this are deleted daily "
        f"({cr.RETENTION_MIN}-{cr.RETENTION_MAX})"
    )


@router.get("", response_model=CallPage, summary="List calls (newest first)")
async def list_calls(
    db: Db,
    _user: Viewer,
    f: Filter,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> CallPage:
    calls, total = await cr.list_calls(db, f, page, page_size)
    return CallPage(
        items=[CallOut.model_validate(c, from_attributes=True) for c in calls],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/summary", response_model=CallSummary, summary="Call counts for the filter")
async def call_summary(db: Db, _user: Viewer, f: Filter) -> CallSummary:
    return CallSummary(**await cr.summary(db, f))


CSV_HEADER = [
    "start",
    "answer",
    "end",
    "direction",
    "from",
    "to",
    "extension",
    "trunk",
    "result",
    "duration_seconds",
    "talk_seconds",
    "menus",
]


@router.get("/export.csv", summary=f"Download the filtered calls as CSV (at most {EXPORT_LIMIT})")
async def export_calls(
    db: Db,
    _user: Viewer,
    f: Filter,
    tz: Annotated[
        str | None,
        Query(max_length=64, description="Time zone for the times; otherwise that of the PBX"),
    ] = None,
) -> Response:
    tz = tz or await pbx_timezone(db)
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise AppError(422, "cdr.invalid_timezone", f"Unknown time zone {tz}") from exc

    def when(value: datetime | None) -> str:
        return value.astimezone(zone).isoformat(timespec="seconds") if value else ""

    calls = await cr.all_calls(db, f, EXPORT_LIMIT)
    rows = [
        [
            when(c.start),
            when(c.answer),
            when(c.end),
            c.direction,
            c.from_number,
            c.to_number,
            c.extension,
            c.trunk,
            c.result,
            str(c.duration),
            str(c.talk),
            excel.menu_text(c.menus),
        ]
        for c in calls
    ]
    return Response(
        content=csv_io.render(rows, CSV_HEADER).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="call-records.csv"'},
    )


@router.get(
    "/export.xlsx", summary=f"Download the filtered calls as an Excel file (at most {EXPORT_LIMIT})"
)
async def export_calls_excel(
    db: Db, _user: Viewer, f: Filter, lang: Language = "en"
) -> StreamingResponse:
    zone = await pbx_timezone(db)
    calls = await cr.all_calls(db, f, EXPORT_LIMIT)
    file = await run_in_threadpool(excel.calls_file, calls, zone, lang)
    return excel_response(file, "call-records.xlsx")


@settings_router.get("", response_model=CallRecordSettings, summary="Call record settings")
async def get_settings(db: Db, _user: Viewer) -> CallRecordSettings:
    return CallRecordSettings(retention_days=await cr.retention_days(db))


@settings_router.put(
    "", response_model=CallRecordSettings, summary="Change call record settings (admin)"
)
async def put_settings(
    body: CallRecordSettings, request: Request, db: Db, user: Admin
) -> CallRecordSettings:
    days = cr.validate_retention(body.retention_days)
    old = await cr.retention_days(db)
    if days != old:
        row = await db.get(AppSetting, cr.RETENTION_KEY)
        if row is None:
            db.add(AppSetting(key=cr.RETENTION_KEY, value=days))
        else:
            row.value = days
        audit(
            db,
            "settings.update",
            actor=user,
            target="call-records",
            ip=client_ip(request),
            details={"retention_days": {"from": old, "to": days}},
        )
        await db.commit()
    return CallRecordSettings(retention_days=days)

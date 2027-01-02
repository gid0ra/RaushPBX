"""Call records: list with filters and paging, CSV export, summary (viewer reads), and the
retention setting (admin changes)."""

from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import call_recordings, callers, csv_io, excel, survey
from rpbx import call_records as cr
from rpbx.api.recordings import RecordingOut
from rpbx.api.reports import Counts, Language, excel_response
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.call_settings import pbx_timezone
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import AppSetting, User
from rpbx.queue_calls import QueueFilter
from rpbx.report_slots import UseSlot, in_thread

router = APIRouter(prefix="/cdr", tags=["call records"])
settings_router = APIRouter(prefix="/settings/call-records", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("reports.view"))]
SettingsViewer = Annotated[User, Depends(require("reports.view", "settings.view"))]
Admin = Annotated[User, Depends(require("system.settings"))]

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
Lost = Literal["any", "queue", "menu", "ring", "voicemail", "refused"]
SurveyKind = Literal["asked", "scored", "low", "1", "2", "3", "4", "5", "transferred", "off"]
Role = Literal["made", "received", "missed", "not-taken"]
QueueResult = Literal["answered", "abandoned", "left", "unfinished", "refused"]


async def call_filter(
    db: Db,
    user: Viewer,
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
    counted: Annotated[bool, Query(description="Without calls to the PBX itself")] = False,
    lost: Annotated[
        Lost | None, Query(description="Incoming calls no person took, by where they ended")
    ] = None,
    role: Annotated[
        Role | None,
        Query(
            description="What the extension did: made, received (took the call), missed (nobody "
            "took it) or not-taken (also when a colleague did)"
        ),
    ] = None,
    via: Annotated[
        str | None,
        Query(
            pattern=r"^([0-9]{1,8}|direct)$",
            description="Last ring group or queue on the way of the call; direct = none",
        ),
    ] = None,
    weekday: Annotated[int | None, Query(ge=1, le=7, description="1 = Monday")] = None,
    hour: Annotated[int | None, Query(ge=0, le=23, description="In the PBX's time zone")] = None,
    talk_from: Annotated[
        int | None, Query(ge=0, le=99_999_999, description="Seconds of talk, at least")
    ] = None,
    talk_to: Annotated[
        int | None, Query(ge=0, le=99_999_999, description="Seconds of talk, less than")
    ] = None,
    queue: Annotated[
        str | None,
        Query(pattern=r"^([0-9]{1,8}|any)$", description="Calls that entered this queue"),
    ] = None,
    queue_result: Annotated[
        QueueResult | None, Query(description="How it ended in the queue")
    ] = None,
    wait_from: Annotated[
        int | None, Query(ge=0, le=99_999_999, description="Seconds waited, at least")
    ] = None,
    wait_to: Annotated[
        int | None, Query(ge=0, le=99_999_999, description="Seconds waited, less than")
    ] = None,
    member: Annotated[
        str | None, Query(pattern=r"^[0-9]{1,8}$", description="Queue member who took the call")
    ] = None,
    member_result: Annotated[
        Literal["answered", "not-picked-up"],
        Query(description="not-picked-up: the member's phone rang in vain"),
    ] = "answered",
    survey: Annotated[
        SurveyKind | None,
        Query(
            description="The survey after the call: asked (played, or the caller hung up first), "
            "scored, low (1 or 2), a score, transferred (no survey), or off"
        ),
    ] = None,
    score_id: Annotated[
        int | None, Query(ge=1, le=2**63 - 1, description="The call with this low score")
    ] = None,
    recorded: Annotated[
        bool, Query(description="Calls with a recording (needs recordings.listen)")
    ] = False,
) -> cr.CallFilter:
    if recorded and "recordings.listen" not in user.permissions:
        raise AppError(403, "auth.forbidden", "Not allowed for your role")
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
    if role and not extension:
        raise AppError(422, "cdr.invalid_filter", "role needs an extension")
    in_queue = None
    if queue:
        in_queue = QueueFilter(
            queue,
            queue_result,
            wait_from,
            wait_to,
            member,
            member_result == "answered",
            survey=survey,
            score_id=score_id,
        )
    elif any(x is not None for x in (queue_result, member, wait_from, wait_to, survey, score_id)):
        raise AppError(422, "cdr.invalid_filter", "This filter needs a queue")
    return cr.CallFilter(
        start_from,
        start_to,
        extension,
        number,
        direction,
        result,
        menu,
        counted=counted,
        lost=lost,
        role=role,
        via=via,
        weekday=weekday,
        hour=hour,
        talk_from=talk_from,
        talk_to=talk_to,
        zone=await pbx_timezone(db),
        queue=in_queue,
        recorded=recorded,
    )


Filter = Annotated[cr.CallFilter, Depends(call_filter)]


class MenuStepOut(BaseModel):
    number: str = Field(description="Voice menu number")
    keys: list[str] = Field(description='Keys pressed there; "-" = no valid key, fallback used')


class ScoreOut(BaseModel):
    queue: str
    member: str = Field(description="The extension that picked up in the queue")
    score: int = Field(ge=1, le=5, description="1 = very poor, 5 = excellent")


class RedirectOut(BaseModel):
    extension: str = Field(description="The caller may not call this one")
    to: str = Field(description='Another extension, "voicemail" or "announcement"')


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
    scores: list[ScoreOut] = Field(
        default=[], description="What the caller answered in the survey, one for each queue"
    )
    redirects: list[RedirectOut] = Field(
        default=[], description="Where a caller was sent who may not call an extension"
    )
    recording: RecordingOut | None = Field(
        default=None, description="Only with the permission recordings.listen"
    )


class CallPage(BaseModel):
    items: list[CallOut]
    total: int
    page: int
    page_size: int


class CallRecordSettings(BaseModel):
    retention_days: int = Field(
        description=f"Records older than this are deleted daily "
        f"({cr.RETENTION_MIN}-{cr.RETENTION_MAX})"
    )


@router.get("", response_model=CallPage, summary="List calls (newest first)")
async def list_calls(
    db: Db,
    user: Viewer,
    f: Filter,
    slot: UseSlot,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> CallPage:
    async with slot(f.start_from, f.start_to):
        calls, total = await cr.list_calls(db, f, page, page_size)
    items = [CallOut.model_validate(c, from_attributes=True) for c in calls]
    scores = await survey.of_calls(db, [c.key for c in calls])
    redirects = await callers.of_calls(db, [c.key for c in calls])
    for call, item in zip(calls, items, strict=True):
        item.scores = [ScoreOut(**asdict(s)) for s in scores.get(call.key, [])]
        item.redirects = [RedirectOut(**asdict(r)) for r in redirects.get(call.key, [])]
    if "recordings.listen" in user.permissions:
        found = await call_recordings.of_calls(db, [c.key for c in calls])
        for call, item in zip(calls, items, strict=True):
            if row := found.get(call.key):
                item.recording = RecordingOut.model_validate(row)
    return CallPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/summary", response_model=Counts, summary="Call counts for the filter")
async def call_summary(db: Db, _user: Viewer, f: Filter, slot: UseSlot) -> Counts:
    async with slot(f.start_from, f.start_to):
        return Counts(**await cr.summary(db, f))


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
    slot: UseSlot,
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

    def render(calls: list[cr.Call]) -> bytes:
        rows = (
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
        )
        return csv_io.render(rows, CSV_HEADER).encode("utf-8")

    async with slot(f.start_from, f.start_to):
        calls = await cr.all_calls(db, f, EXPORT_LIMIT)
        await db.commit()  # the file needs no connection
        content = await in_thread(render, calls)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="call-records.csv"'},
    )


@router.get(
    "/export.xlsx", summary=f"Download the filtered calls as an Excel file (at most {EXPORT_LIMIT})"
)
async def export_calls_excel(
    db: Db, _user: Viewer, f: Filter, slot: UseSlot, lang: Language = "en"
) -> StreamingResponse:
    zone = await pbx_timezone(db)
    async with slot(f.start_from, f.start_to):
        calls = await cr.all_calls(db, f, EXPORT_LIMIT)
        await db.commit()  # the file needs no connection
        file = await in_thread(excel.calls_file, calls, zone, lang)
    return excel_response(file, "call-records.xlsx")


@settings_router.get("", response_model=CallRecordSettings, summary="Call record settings")
async def get_settings(db: Db, _user: SettingsViewer) -> CallRecordSettings:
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
        # A recording goes with its call at the latest: keeping calls shorter can delete recordings.
        keep = (await call_recordings.load_settings(db)).keep_days
        if min(days, keep) < min(old, keep):
            need(user, "recordings.settings")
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

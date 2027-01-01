"""Reports: totals of a period (viewer reads), also as an Excel file."""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated, BinaryIO, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from rpbx import excel, report_survey, report_trends, reports
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.call_settings import pbx_timezone
from rpbx.deps import get_session as get_db
from rpbx.models import AppSetting, User
from rpbx.report_slots import UseSlot, in_thread

router = APIRouter(prefix="/reports", tags=["reports"])
settings_router = APIRouter(prefix="/settings/reports", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("reports.view"))]
SettingsViewer = Annotated[User, Depends(require("reports.view", "settings.view"))]
Admin = Annotated[User, Depends(require("system.settings"))]
Follower = Annotated[User, Depends(require("reports.manage"))]
Direction = Literal["internal", "outbound", "inbound"]
Language = Annotated[Literal["en", "fa"], Query(description="Language of the headings")]


async def report_period(
    db: Db,
    first: Annotated[date, Query(alias="from", description="First day, in the PBX's time zone")],
    last: Annotated[date, Query(alias="to", description="Last day (included)")],
) -> reports.Period:
    return reports.make_period(first, last, await pbx_timezone(db))


Period = Annotated[reports.Period, Depends(report_period)]


class Counts(BaseModel):
    total: int
    answered: int
    inbound: int
    outbound: int
    internal: int
    inbound_missed: int = Field(description="Incoming calls no person took (without unknown)")
    unknown: int = Field(description="Taken by the PBX; not known whether a person answered")
    service: int = Field(description="Calls to the PBX itself: 600, *97, *77; in no other count")
    inbound_answered: int
    outbound_answered: int


class DayCounts(Counts):
    date: date


class HourCounts(Counts):
    weekday: int = Field(description="1 = Monday to 7 = Sunday")
    hour: int


class ExtensionCounts(BaseModel):
    number: str
    name: str = Field(description="Empty when the extension does not exist any more")
    made: int = Field(description="Calls to others, without calls to the PBX itself (*97, 600)")
    made_answered: int
    received: int = Field(description="Calls this extension took, also from groups and queues")
    missed: int = Field(description="Calls that rang here and that nobody took")
    talk: int = Field(description="Seconds, calls made and taken")


class LostCounts(BaseModel):
    """Where the missed incoming calls ended; the sum is ``inbound_missed``."""

    queue: int = Field(description="Hung up in a queue, or sent on from there without an answer")
    menu: int = Field(description="Hung up in a voice menu")
    ring: int = Field(description="Nobody picked up")
    voicemail: int
    refused: int = Field(description="No route, all lines busy, not allowed")


class QueueNumbers(BaseModel):
    entered: int = Field(description="answered + abandoned + left + unfinished")
    answered: int
    abandoned: int = Field(description="The caller hung up while waiting")
    left: int = Field(description="Sent on without an answer: waited too long, or nobody there")
    unfinished: int = Field(description="No end in the queue log, e.g. Asterisk was restarted")
    refused: int = Field(description="Could not join: queue full or nobody there; not in entered")
    in_target: int = Field(description="Answered after less than target seconds")
    wait_average: int | None = Field(description="Seconds until an answer; empty without one")
    wait_longest: int | None = Field(description="Seconds, all callers")


class QueueCounts(QueueNumbers):
    number: str
    name: str = Field(description="Empty when the queue does not exist any more")


class ReportOut(BaseModel):
    first: date
    last: date
    timezone: str
    start: datetime = Field(description="Use start and end as from and to of the call list")
    end: datetime
    totals: Counts
    days: list[DayCounts]
    hours: list[HourCounts] = Field(description="Only hours with calls")
    extensions: list[ExtensionCounts]
    lost: LostCounts
    queue_totals: QueueNumbers = Field(description="Each call once, also after several queues")
    queues: list[QueueCounts]
    target: int = Field(description="Seconds; the setting for in_target")
    calls_since: datetime | None = Field(
        description="The first call record; nothing is known about the time before"
    )
    queues_since: datetime | None = Field(
        description="Queue events are stored from this time on; empty = none yet"
    )


@router.get("/calls", response_model=ReportOut, summary="Totals of a period")
async def call_report(db: Db, _user: Viewer, period: Period, slot: UseSlot) -> ReportOut:
    async with slot(period.start, period.end):
        report = await reports.build(db, period)
    return ReportOut(
        first=period.first,
        last=period.last,
        timezone=period.zone,
        start=period.start,
        end=period.end,
        totals=Counts(**report.totals),
        days=[DayCounts(**d) for d in report.days],
        hours=[HourCounts(**h) for h in report.hours],
        extensions=[ExtensionCounts(**e) for e in report.extensions],
        lost=LostCounts(**report.lost),
        queue_totals=QueueNumbers(**report.queue_totals),
        queues=[QueueCounts(**q) for q in report.queues],
        target=report.target,
        calls_since=report.calls_since,
        queues_since=report.queues_since,
    )


class QueueHour(QueueNumbers):
    hour: int


class WaitStep(BaseModel):
    start: int = Field(description="Seconds waited, included")
    end: int | None = Field(description="Not included; empty = no end")
    answered: int
    abandoned: int
    left: int


class MemberCounts(BaseModel):
    number: str
    name: str
    answered: int
    not_picked_up: int = Field(
        description="Calls that rang here until the time was over and that this member never took"
    )
    talk: int = Field(description="Seconds, calls of this queue")


class QueueReport(BaseModel):
    number: str
    name: str
    target: int
    queues_since: datetime | None
    totals: QueueNumbers
    hours: list[QueueHour] = Field(description="Hour of the day; only hours with calls")
    waits: list[WaitStep]
    members: list[MemberCounts]


class MadeResult(BaseModel):
    direction: Direction
    result: str
    count: int


class Source(BaseModel):
    number: str = Field(description="Queue or ring group the call came through; empty = direct")
    name: str
    count: int


class ExtensionDay(BaseModel):
    date: date
    made: int
    received: int
    talk: int


class ExtensionReport(BaseModel):
    number: str
    name: str
    calls_since: datetime | None
    made: int
    made_answered: int
    received: int
    missed: int = Field(description="Rang here and nobody took it")
    not_taken: int = Field(description="missed, and calls a colleague took")
    talk: int
    talk_average: int | None
    results: list[MadeResult]
    sources: list[Source]
    days: list[ExtensionDay]


class NamedQueue(BaseModel):
    number: str
    name: str


class TrendHour(BaseModel):
    weekday: int = Field(description="1 = Monday to 7 = Sunday")
    hour: int
    count: int


class TalkStep(BaseModel):
    start: int = Field(description="Seconds of talk, included")
    end: int | None = Field(description="Not included; empty = no end")
    count: int


class TargetDay(BaseModel):
    date: date
    answered: int
    in_target: int


class TrendMember(BaseModel):
    number: str
    name: str
    answered: int
    not_picked_up: int
    talk_average: int | None = Field(description="Seconds per answered call")
    ring_average: int | None = Field(
        description="Seconds the phone rang before this member took it"
    )


class TrendsReport(BaseModel):
    """Without a queue: hours and lengths of the incoming calls, days and members of all queues
    (each call once). With a queue: everything about the calls that entered it."""

    queue: str
    queues: list[NamedQueue]
    target: int
    calls_since: datetime | None
    queues_since: datetime | None
    hours: list[TrendHour] = Field(description="Only hours with calls")
    weekdays: dict[int, int] = Field(
        description="How many of each weekday the period has, of the days something is stored about"
    )
    lengths: list[TalkStep] = Field(description="Answered calls by length of the conversation")
    days: list[TargetDay]
    answered: int = Field(description="Calls answered in queues; the sum of days and of members")
    members: list[TrendMember] = Field(description="By name")


class RateSpan(BaseModel):
    first: date
    last: date
    answered: int
    total: int = Field(description="Calls whose result is known; with a queue, those that entered")
    finished: bool


class RatesReport(BaseModel):
    scale: Literal["weeks", "months"]
    since: datetime | None
    spans: list[RateSpan]


class ScoreCount(BaseModel):
    score: int
    count: int


class SurveyMember(BaseModel):
    number: str
    name: str
    asked: int
    scored: int
    average: float | None


class FollowUp(BaseModel):
    done_at: datetime | None = Field(description="Empty = nobody has taken care of it yet")
    done_by: str | None


class LowScore(FollowUp):
    event_id: int = Field(description="score_id of the call list")
    score: int
    member: str
    member_name: str
    queue: str
    queue_name: str
    caller: str
    start: datetime


class SurveySpan(BaseModel):
    first: date
    last: date
    asked: int
    scored: int
    average: float | None = Field(description="Of all scores of the span; empty without one")
    finished: bool


class SurveyReport(BaseModel):
    """Scores of the survey after a call in a queue. Each call counts once."""

    queue: str
    since: datetime | None = Field(description="The first call that could have a survey")
    asked: int = Field(
        description="Answered calls in which the survey was played or could have been: the base"
    )
    scored: int = Field(description="Calls with a score")
    average: float | None = Field(description="Of all scores of the period, 1 to 5")
    scores: list[ScoreCount]
    transferred: int = Field(description="Passed on by the agent: no survey, not in asked")
    off: int = Field(description="Answered without a survey: switched off, or from an extension")
    members: list[SurveyMember] = Field(description="By name")
    low_total: int = Field(description="Scores of 1 and 2")
    low_done: int = Field(description="Of them, taken care of")
    low: list[LowScore] = Field(
        description=f"At most {report_survey.LOW_ROWS}: open ones first, then the newest"
    )
    scale: Literal["weeks", "months"]
    spans: list[SurveySpan]


class FollowUpChange(BaseModel):
    done: bool


class ReportSettings(BaseModel):
    answer_target: int = Field(
        description=f"Seconds in a queue that count as answered in time "
        f"({reports.TARGET_MIN}-{reports.TARGET_MAX})"
    )


Number = Annotated[str, Path(pattern=r"^[0-9]{1,8}$")]


@router.get("/queues/{number}", response_model=QueueReport, summary="One queue in a period")
async def queue_report(
    db: Db, _user: Viewer, period: Period, number: Number, slot: UseSlot
) -> QueueReport:
    async with slot(period.start, period.end):
        return QueueReport(**await reports.queue_detail(db, period, number))


@router.get(
    "/extensions/{number}", response_model=ExtensionReport, summary="One extension in a period"
)
async def extension_report(
    db: Db, _user: Viewer, period: Period, number: Number, slot: UseSlot
) -> ExtensionReport:
    async with slot(period.start, period.end):
        return ExtensionReport(**await reports.extension_detail(db, period, number))


QueueNumber = Annotated[
    str, Query(pattern=r"^([0-9]{1,8})?$", description="One queue; empty = all calls")
]


@router.get("/trends", response_model=TrendsReport, summary="Charts of a period")
async def trends_report(
    db: Db, _user: Viewer, period: Period, slot: UseSlot, queue: QueueNumber = ""
) -> TrendsReport:
    async with slot(period.start, period.end):
        return TrendsReport(**await report_trends.trends(db, period, queue))


@router.get("/rates", response_model=RatesReport, summary="Answer rate by week or month")
async def rates_report(
    db: Db,
    _user: Viewer,
    last: Annotated[
        date, Query(alias="to", description="The last week or month is the one of this day")
    ],
    slot: UseSlot,
    scale: Literal["weeks", "months"] = "weeks",
    lang: Annotated[
        Literal["en", "fa"], Query(description="fa: weeks from Saturday, Shamsi months")
    ] = "en",
    queue: QueueNumber = "",
) -> RatesReport:
    zone, persian = await pbx_timezone(db), lang == "fa"
    reports.make_period(last, last, zone)  # a day that can be counted with
    whole = report_trends.rates_period(last, zone, [scale], persian)
    async with slot(whole.start, whole.end):
        found = await report_trends.rates(db, last, zone, [scale], persian, queue)
        return RatesReport(**found[scale])


@router.get("/survey", response_model=SurveyReport, summary="Scores of the survey in a period")
async def survey_report(
    db: Db,
    _user: Viewer,
    period: Period,
    slot: UseSlot,
    scale: Literal["weeks", "months"] = "weeks",
    lang: Annotated[
        Literal["en", "fa"], Query(description="fa: weeks from Saturday, Shamsi months")
    ] = "en",
    queue: QueueNumber = "",
) -> SurveyReport:
    persian = lang == "fa"
    whole = report_trends.rates_period(period.last, period.zone, [scale], persian)
    async with slot(min(period.start, whole.start), max(period.end, whole.end)):
        found = await report_survey.summary(db, period, queue)
        trend = await report_survey.trend(db, period.last, period.zone, [scale], persian, queue)
        return SurveyReport(**found, scale=scale, spans=trend[scale])


@router.put(
    "/survey/scores/{event_id}",
    response_model=FollowUp,
    summary="Mark a low score as taken care of (admin)",
)
async def put_follow_up(
    event_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
    body: FollowUpChange,
    request: Request,
    db: Db,
    user: Follower,
) -> FollowUp:
    now, changed = await report_survey.follow_up(db, event_id, body.done, user.username)
    if changed:
        audit(
            db,
            "survey.follow_up",
            actor=user,
            target=f"score:{event_id}",
            ip=client_ip(request),
            details={"done": body.done},
        )
    await db.commit()
    return FollowUp(**now)


@settings_router.get("", response_model=ReportSettings, summary="Report settings")
async def get_settings(db: Db, _user: SettingsViewer) -> ReportSettings:
    return ReportSettings(answer_target=await reports.answer_target(db))


@settings_router.put("", response_model=ReportSettings, summary="Change report settings (admin)")
async def put_settings(
    body: ReportSettings, request: Request, db: Db, user: Admin
) -> ReportSettings:
    seconds = reports.validate_target(body.answer_target)
    old = await reports.answer_target(db)
    if seconds != old:
        await db.merge(AppSetting(key=reports.TARGET_KEY, value=seconds))
        audit(
            db,
            "settings.update",
            actor=user,
            target="reports",
            ip=client_ip(request),
            details={"answer_target": {"from": old, "to": seconds}},
        )
        await db.commit()
    return ReportSettings(answer_target=seconds)


def excel_response(file: BinaryIO, name: str) -> StreamingResponse:
    def parts() -> Iterator[bytes]:
        while part := file.read(256 * 1024):
            yield part

    return StreamingResponse(
        parts(),
        media_type=excel.MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
        background=BackgroundTask(file.close),
    )


@router.get("/calls.xlsx", summary="Download the totals of a period as an Excel file")
async def call_report_file(
    db: Db, _user: Viewer, period: Period, slot: UseSlot, lang: Language = "en"
) -> StreamingResponse:
    scales, persian = report_trends.SCALES, lang == "fa"
    longest = report_trends.rates_period(period.last, period.zone, scales, persian)
    # The answer rate looks back a year, so this is a long question also for a short period.
    async with slot(min(period.start, longest.start), max(period.end, longest.end)):
        report = await reports.build(db, period)
        before = await reports.build(db, period.before)
        members = {
            q["number"]: (await reports.queue_detail(db, period, q["number"]))["members"]
            for q in report.queues
        }
        trends = await report_trends.trends(db, period)
        rates = await report_trends.rates(db, period.last, period.zone, scales, persian)
        survey = await report_survey.summary(db, period)
        survey["spans"] = await report_survey.trend(db, period.last, period.zone, scales, persian)
        await db.commit()  # the file needs no connection
        file = await in_thread(
            excel.report_file, report, before, members, trends, rates, survey, lang
        )
    return excel_response(file, f"report-{period.first}-{period.last}.xlsx")

"""Reports: totals of a period (viewer reads), also as an Excel file."""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated, BinaryIO, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from rpbx import excel, reports
from rpbx.auth.deps import require
from rpbx.call_settings import pbx_timezone
from rpbx.deps import get_session as get_db
from rpbx.models import User

router = APIRouter(prefix="/reports", tags=["reports"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("reports.view"))]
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


class QueueCounts(BaseModel):
    number: str
    name: str = Field(description="Empty when the queue does not exist any more")
    entered: int
    answered: int
    abandoned: int = Field(description="The caller hung up while waiting")
    left: int = Field(description="Sent on without an answer: waited too long, or nobody there")
    wait_average: int | None = Field(description="Seconds until an answer; empty without one")
    wait_longest: int | None = Field(description="Seconds, all callers")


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
    queues: list[QueueCounts]
    queues_since: datetime | None = Field(
        description="Queue events are stored from this time on; empty = none yet"
    )


@router.get("/calls", response_model=ReportOut, summary="Totals of a period")
async def call_report(db: Db, _user: Viewer, period: Period) -> ReportOut:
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
        queues=[QueueCounts(**q) for q in report.queues],
        queues_since=report.queues_since,
    )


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
    db: Db, _user: Viewer, period: Period, lang: Language = "en"
) -> StreamingResponse:
    report = await reports.build(db, period)
    file = await run_in_threadpool(excel.report_file, report, lang)
    return excel_response(file, f"report-{period.first}-{period.last}.xlsx")

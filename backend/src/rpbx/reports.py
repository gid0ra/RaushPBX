"""Totals for the reports: per day, per hour of the week, per extension and per queue.

They are worked out from the same rows as the call list (``call_records.calls_query``), so both
agree for the same period. Days and hours are those of the PBX's time zone. Calls whose result is
not known are counted on their own, never as answered or missed.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Integer, String, case, cast, func, literal, null, select, tuple_, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.call_records import CallFilter, call_key_expr, calls_query, rung_extension_expr
from rpbx.errors import AppError
from rpbx.models import CallQueue, CallRecord, Extension, QueueEvent

MAX_DAYS = 366
QUEUE_PREFIX = "rpbx-"
# A call that reached an extension's phone (or its number) and was not taken there or elsewhere.
MISSED = ("no-answer", "busy", "failed", "voicemail")

COUNTS = ("total", "answered", "inbound", "outbound", "internal", "inbound_missed", "unknown")
EXTENSION_COUNTS = ("made", "made_answered", "received", "missed", "talk")


@dataclass(frozen=True)
class Period:
    first: date
    last: date  # included
    zone: str

    @property
    def start(self) -> datetime:
        return datetime.combine(self.first, time.min, ZoneInfo(self.zone))

    @property
    def end(self) -> datetime:
        return datetime.combine(self.last + timedelta(days=1), time.min, ZoneInfo(self.zone))

    @property
    def days(self) -> list[date]:
        return [self.first + timedelta(days=i) for i in range((self.last - self.first).days + 1)]


def make_period(first: date, last: date, zone: str) -> Period:
    # The first years of the calendar would leave the range of datetime in some time zones.
    if not date(2000, 1, 1) <= first <= last <= date(2999, 12, 31):
        raise AppError(422, "report.invalid_period", "The last day must not be before the first")
    if (last - first).days >= MAX_DAYS:
        raise AppError(422, "report.period_too_long", f"A report covers at most {MAX_DAYS} days")
    return Period(first, last, zone)


@dataclass
class Report:
    period: Period
    totals: dict[str, int]
    days: list[dict]  # every day of the period, also those without calls
    hours: list[dict]  # weekday (1 = Monday), hour; only hours with calls
    extensions: list[dict]
    queues: list[dict]
    queues_since: datetime | None  # queue events are stored from this time on


def _calls_statement(period: Period):
    """One statement for totals, days, hours and extensions: the calls are worked out once."""
    calls = calls_query(CallFilter(start_from=period.start, start_to=period.end)).order_by(None)
    calls = calls.cte("calls").prefix_with("MATERIALIZED")
    c = calls.c
    answered = c.result == "answered"

    local = func.timezone(period.zone, c.start)
    timed = select(
        func.to_char(local, "YYYY-MM-DD").label("day"),
        cast(func.extract("isodow", local), Integer).label("weekday"),
        cast(func.extract("hour", local), Integer).label("hour"),
        c.direction,
        c.result,
    ).subquery()
    n = timed.c
    by_time = select(
        case((func.grouping(n.day) == 0, "day"), (func.grouping(n.hour) == 0, "hour"), else_="all")
        .cast(String)
        .label("kind"),
        n.day.label("key"),
        n.weekday,
        n.hour,
        func.count(),
        func.count().filter(n.result == "answered"),
        func.count().filter(n.direction == "inbound"),
        func.count().filter(n.direction == "outbound"),
        func.count().filter(n.direction == "internal"),
        func.count().filter(n.direction == "inbound", n.result.not_in(("answered", "unknown"))),
        func.count().filter(n.result == "unknown"),
    ).group_by(func.grouping_sets(n.day, tuple_(n.weekday, n.hour), tuple_()))

    def part(extension, made, made_answered, received, missed, talk):
        return select(
            extension.label("extension"),
            made.label("made"),
            made_answered.label("made_answered"),
            received.label("received"),
            missed.label("missed"),
            talk.label("talk"),
        )

    zero, one = literal(0, Integer), literal(1, Integer)
    made = part(
        c.from_number, one, cast(answered, Integer), zero, zero, case((answered, c.talk), else_=0)
    ).where(c.direction.in_(("internal", "outbound")), c.result != "service")
    received = part(c.rung, zero, zero, one, zero, c.talk).where(
        c.direction.in_(("internal", "inbound")), answered, c.rung.is_not(None)
    )
    # Every extension that rang (or was called while its phone was away) in a call nobody took,
    # once per call. A group call that a colleague took is not in here.
    target = func.coalesce(
        rung_extension_expr(),
        case(
            (func.coalesce(CallRecord.rpbx_ivr, "") != "", None),
            (CallRecord.rpbx_direction == "internal", CallRecord.rpbx_to),
            else_=CallRecord.rpbx_extension,
        ),
    )
    rang = (
        select(c.call_key, target.label("extension"))
        .distinct()
        .select_from(CallRecord)
        .join(calls, c.call_key == call_key_expr())
        .where(
            CallRecord.start >= period.start,
            CallRecord.start < period.end,
            CallRecord.rpbx_direction.in_(("internal", "inbound")),
            c.result.in_(MISSED),
        )
        .subquery()
    )
    missed = part(rang.c.extension, zero, zero, zero, one, zero)
    parts = union_all(made, received, missed).subquery()
    p = parts.c
    by_extension = (
        select(
            literal("extension", String),
            p.extension,
            cast(null(), Integer),
            cast(null(), Integer),
            func.count().filter(p.made == 1),
            func.sum(p.made_answered),
            func.sum(p.received),
            func.sum(p.missed),
            func.sum(p.talk),
            literal(0, Integer),
            literal(0, Integer),
        )
        .where(p.extension.regexp_match("^[0-9]{1,8}$"))
        .group_by(p.extension)
    )
    return union_all(by_time, by_extension)


def _number(value):
    """A number from the queue log's text columns; anything else counts as not there."""
    return case((value.regexp_match("^[0-9]{1,8}$"), cast(value, Integer)))


async def _queues(db: AsyncSession, period: Period) -> list[dict]:
    q = QueueEvent

    def value(n: int):
        column = getattr(q, f"data{n}")
        return _number(func.coalesce(column, func.split_part(q.data, "|", n)))

    answered = q.event == "CONNECT"
    gave_up = q.event == "ABANDON"
    left = q.event.in_(("EXITWITHTIMEOUT", "EXITEMPTY", "EXITWITHKEY"))
    # CONNECT has the seconds waited first; the others after the two positions.
    waited = case((answered, value(1)), (gave_up | left, value(3)))
    rows = await db.execute(
        select(
            q.queuename,
            func.count().filter(q.event == "ENTERQUEUE"),
            func.count().filter(answered),
            func.count().filter(gave_up),
            func.count().filter(left),
            func.avg(waited).filter(answered),
            func.max(waited),
        )
        .where(q.time >= period.start, q.time < period.end, q.queuename.startswith(QUEUE_PREFIX))
        .group_by(q.queuename)
        .order_by(q.queuename)
    )
    return [
        {
            "number": name.removeprefix(QUEUE_PREFIX),
            "entered": entered,
            "answered": taken,
            "abandoned": abandoned,
            "left": other,
            "wait_average": None if average is None else round(average),
            "wait_longest": longest,
        }
        for name, entered, taken, abandoned, other, average, longest in rows
        if entered or taken or abandoned or other
    ]


async def _names(db: AsyncSession, model) -> dict[str, str]:
    label = model.display_name if model is Extension else model.name
    return {number: name for number, name in await db.execute(select(model.number, label))}


async def build(db: AsyncSession, period: Period) -> Report:
    # Sorting a month of calls in memory; only for this transaction.
    await db.execute(select(func.set_config("work_mem", "64MB", True)))
    days = {d.isoformat(): dict.fromkeys(COUNTS, 0) for d in period.days}
    totals = dict.fromkeys(COUNTS, 0)
    hours, extensions = [], []
    names = await _names(db, Extension)
    for kind, key, weekday, hour, *numbers in await db.execute(_calls_statement(period)):
        values = [int(n) for n in numbers]
        counts = dict(zip(COUNTS, values, strict=True))
        if kind == "all":
            totals = counts
        elif kind == "day":
            days[key] = counts
        elif kind == "hour":
            hours.append({"weekday": weekday, "hour": hour} | counts)
        else:
            extensions.append(
                {"number": key, "name": names.get(key, "")}
                | dict(zip(EXTENSION_COUNTS, values[:5], strict=True))
            )
    queue_names = await _names(db, CallQueue)
    queues = await _queues(db, period)
    return Report(
        period=period,
        totals=totals,
        days=[{"date": date.fromisoformat(d)} | counts for d, counts in sorted(days.items())],
        hours=sorted(hours, key=lambda h: (h["weekday"], h["hour"])),
        extensions=sorted(extensions, key=lambda e: (len(e["number"]), e["number"])),
        queues=[q | {"name": queue_names.get(q["number"], "")} for q in queues],
        queues_since=await db.scalar(select(func.min(QueueEvent.time))),
    )

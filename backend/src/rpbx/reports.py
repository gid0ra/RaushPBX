"""Totals for the reports: per day, per hour of the week, per extension and per queue.

They are worked out from the same rows as the call list (``call_records.calls_query``), so both
agree for the same period, and each number has a filter of the list that shows its calls. Days and
hours are those of the PBX's time zone. Calls whose result is not known are counted on their own,
never as answered or missed.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Date,
    Integer,
    String,
    and_,
    case,
    cast,
    func,
    literal,
    null,
    select,
    tuple_,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import queue_calls
from rpbx.call_expr import call_key_expr, target_expr
from rpbx.call_records import (
    COUNTS,
    LOST,
    MISSED,
    CallFilter,
    calls_query,
    count_columns,
    period_where,
)
from rpbx.errors import AppError
from rpbx.models import AppSetting, CallQueue, CallRecord, Extension, QueueEvent, RingGroup

MAX_DAYS = 366

# "Answered in time": the caller waited in the queue less than this many seconds.
TARGET_KEY = "reports.answer_target"
TARGET_DEFAULT = 20
TARGET_MIN, TARGET_MAX = 5, 600
# The waiting times are shown in these steps (seconds; the last one has no end).
WAIT_STEPS = (0, 10, 20, 40, 60)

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

    @property
    def before(self) -> "Period":
        """As many days, right before this period."""
        days = timedelta(days=len(self.days))
        return Period(self.first - days, self.last - days, self.zone)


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
    lost: dict[str, int]  # LOST: where the missed incoming calls ended
    queue_totals: dict  # each call once, whatever the number of queues it passed
    queues: list[dict]
    target: int
    calls_since: datetime | None  # the first call record; nothing is known about the days before
    queues_since: datetime | None  # queue events are stored from this time on


def _calls_statement(period: Period):
    """One statement for totals, days, hours and extensions: the calls are worked out once."""
    calls = calls_query(CallFilter(start_from=period.start, start_to=period.end)).order_by(None)
    calls = calls.cte("calls").prefix_with("MATERIALIZED")
    c = calls.c
    answered = c.result == "answered"

    local = func.timezone(period.zone, c.start)
    timed = select(
        cast(local, Date).label("day"),
        cast(func.extract("isodow", local), Integer).label("weekday"),
        cast(func.extract("hour", local), Integer).label("hour"),
        c.direction,
        c.result,
        c.service,
        c.lost,
    ).subquery()
    n = timed.c
    by_time = select(
        case((func.grouping(n.day) == 0, "day"), (func.grouping(n.hour) == 0, "hour"), else_="all")
        .cast(String)
        .label("kind"),
        cast(n.day, String).label("key"),
        n.weekday,
        n.hour,
        *count_columns(n),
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
    ).where(c.direction.in_(("internal", "outbound")), ~c.service)
    received = part(c.rung, zero, zero, one, zero, c.talk).where(
        c.direction.in_(("internal", "inbound")), answered, c.rung.is_not(None)
    )
    # Every extension that rang (or was called while its phone was away) in a call nobody took,
    # once per call. A group call that a colleague took is not in here.
    rang = (
        select(c.call_key, target_expr().label("extension"))
        .distinct()
        .select_from(CallRecord)
        .join(calls, c.call_key == call_key_expr())
        .where(
            *period_where(period.start, period.end),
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
            *[literal(0, Integer)] * (len(COUNTS) - 5),
        )
        .where(p.extension.regexp_match("^[0-9]{1,8}$"))
        .group_by(p.extension)
    )
    by_loss = select(
        literal("lost", String),
        n.lost,
        cast(null(), Integer),
        cast(null(), Integer),
        func.count(),
        *[literal(0, Integer)] * (len(COUNTS) - 1),
    )
    by_loss = by_loss.where(n.lost.is_not(None)).group_by(n.lost)
    return union_all(by_time, by_extension, by_loss)


QUEUE_COUNTS = ("entered", "answered", "abandoned", "left", "unfinished", "refused", "in_target",
                "wait_average", "wait_longest")  # fmt: skip


def _queue_columns(v, target: int) -> list:
    """The numbers of ``QUEUE_COUNTS`` over rows of ``queue_calls.visits``."""
    answered = v.outcome == "answered"
    return [
        func.count().filter(v.outcome != "refused"),
        *(func.count().filter(v.outcome == o) for o in queue_calls.OUTCOMES),
        func.count().filter(answered, v.wait < target),
        cast(func.round(func.avg(v.wait).filter(answered)), Integer),
        func.max(v.wait),
    ]


def _visits(period: Period, queue: str = queue_calls.ANY):
    where = period_where(period.start, period.end)
    return queue_calls.visits(where, period.start, period.end, queue)


async def _queues(db: AsyncSession, period: Period, target: int) -> tuple[dict, list[dict]]:
    """All queues together (each call once), and each queue."""
    visit = _visits(period).cte("visits").prefix_with("MATERIALIZED")
    best = queue_calls.one_per_call(visit).subquery()
    v = visit.c
    rows = await db.execute(
        union_all(
            select(cast(null(), String).label("queue"), *_queue_columns(best.c, target)),
            select(v.queue, *_queue_columns(v, target)).group_by(v.queue),
        )
    )
    totals, queues = {}, []
    for number, *values in rows:
        counts = dict(zip(QUEUE_COUNTS, values, strict=True))
        if number is None:
            totals = counts
        else:
            queues.append({"number": number} | counts)
    names = await _names(db, CallQueue)
    queues.sort(key=lambda q: q["number"])
    return totals, [q | {"name": names.get(q["number"], "")} for q in queues]


async def _tune(db: AsyncSession) -> None:
    """For this transaction: sort a month of calls in memory, and do not compile the statement
    first (JIT), which took longer than it saved."""
    await db.execute(
        select(func.set_config("work_mem", "128MB", True), func.set_config("jit", "off", True))
    )


async def queue_detail(db: AsyncSession, period: Period, number: str) -> dict:
    """One queue: its counts, per hour of the day, the waiting times, and its members."""
    await _tune(db)
    target = await answer_target(db)
    raw = _visits(period, number).subquery()
    visit = select(
        raw,
        cast(func.extract("hour", func.timezone(period.zone, raw.c.start)), Integer).label("hour"),
        case(*((raw.c.wait >= s, i) for i, s in reversed(list(enumerate(WAIT_STEPS)))), else_=0)
        .cast(Integer)
        .label("step"),
    )
    visit = visit.cte("visits").prefix_with("MATERIALIZED")
    v = visit.c
    missed = queue_calls.not_picked_up(visit, period.start, period.end).subquery().c
    answered = v.outcome == "answered"
    nothing, no_key = literal(0, Integer), cast(null(), String)

    def part(kind: str, key, *counts):
        row = select(literal(kind, String).label("kind"), key, *counts)
        return row.add_columns(*[nothing] * (len(QUEUE_COUNTS) - len(counts)))

    rows = await db.execute(
        union_all(
            part("all", no_key, *_queue_columns(v, target)),
            part("hour", cast(v.hour, String), *_queue_columns(v, target)).group_by(v.hour),
            part(
                "wait",
                cast(v.step, String),
                *(func.count().filter(v.outcome == o) for o in ("answered", "abandoned", "left")),
            )
            .where(v.wait.is_not(None))
            .group_by(v.step),
            part("member", v.member, func.count(), func.sum(v.talk))
            .where(answered)
            .group_by(v.member),
            part("rang", missed.member, func.count()).group_by(missed.member),
        )
    )
    totals: dict = {}
    hours, members = [], {}
    waits = [
        {"start": s, "end": e, "answered": 0, "abandoned": 0, "left": 0}
        for s, e in zip(WAIT_STEPS, (*WAIT_STEPS[1:], None), strict=True)
    ]
    for kind, key, *values in rows:
        if kind == "all":
            totals = dict(zip(QUEUE_COUNTS, values, strict=True))
        elif kind == "hour":
            hours.append({"hour": int(key)} | dict(zip(QUEUE_COUNTS, values, strict=True)))
        elif kind == "wait":
            waits[int(key)] |= dict(zip(("answered", "abandoned", "left"), values[:3], strict=True))
        else:
            member = members.setdefault(key, {"answered": 0, "talk": 0, "not_picked_up": 0})
            if kind == "rang":
                member["not_picked_up"] = values[0]
            else:
                member |= {"answered": values[0], "talk": int(values[1])}
    names = await _names(db, Extension)
    return {
        "number": number,
        "name": (await _names(db, CallQueue)).get(number, ""),
        "target": target,
        "queues_since": await _first(db, QueueEvent.time),
        "totals": totals,
        "hours": sorted(hours, key=lambda h: h["hour"]),
        "waits": waits,
        "members": [
            {"number": n, "name": names.get(n, "")} | m
            for n, m in sorted(members.items(), key=lambda i: (-i[1]["answered"], i[0]))
        ],
    }


async def extension_detail(db: AsyncSession, period: Period, number: str) -> dict:
    """One extension: calls taken by where they came from, results of calls made, per day."""
    await _tune(db)
    f = CallFilter(
        start_from=period.start, start_to=period.end, extension=number, role="any", counted=True
    )
    raw = calls_query(f).order_by(None).subquery()
    local = func.timezone(period.zone, raw.c.start)
    calls = select(raw, func.to_char(local, "YYYY-MM-DD").label("day"))
    c = calls.cte("calls").prefix_with("MATERIALIZED").c
    answered = c.result == "answered"
    made = and_(c.from_number == number, c.direction.in_(("internal", "outbound")))
    took = and_(c.direction.in_(("internal", "inbound")), answered, c.rung == number)
    missed = and_(c.reached, c.direction != "outbound", c.result.in_(MISSED))
    colleague = and_(c.reached, c.direction != "outbound", answered, ~took)
    talk = func.coalesce(func.sum(c.talk).filter(answered), 0)
    nothing = literal("", String)
    rows = await db.execute(
        union_all(
            select(literal("made", String).label("kind"), c.direction, c.result, func.count(), talk)
            .where(made)
            .group_by(c.direction, c.result),
            select(literal("received", String), c.via, nothing, func.count(), talk)
            .where(took)
            .group_by(c.via),
            select(literal("missed", String), nothing, nothing, func.count(), literal(0)).where(
                missed
            ),
            select(literal("colleague", String), nothing, nothing, func.count(), literal(0)).where(
                colleague
            ),
            select(literal("day_made", String), c.day, nothing, func.count(), talk)
            .where(made)
            .group_by(c.day),
            select(literal("day_received", String), c.day, nothing, func.count(), talk)
            .where(took)
            .group_by(c.day),
        )
    )
    days = {d.isoformat(): {"made": 0, "received": 0, "talk": 0} for d in period.days}
    results, sources = [], []
    missed_calls = colleagues = seconds = received = 0
    names = await _names(db, CallQueue) | await _names(db, RingGroup)
    for kind, key, result, count, talked in rows:
        if kind == "made":
            results.append({"direction": key, "result": result, "count": count})
            seconds += int(talked)
        elif kind == "received":
            sources.append({"number": key, "name": names.get(key, ""), "count": count})
            received += count
            seconds += int(talked)
        elif kind == "missed":
            missed_calls = count
        elif kind == "colleague":
            colleagues = count
        else:
            days[key][kind.removeprefix("day_")] = count
            days[key]["talk"] += int(talked)
    taken = sum(r["count"] for r in results if r["result"] == "answered")
    return {
        "number": number,
        "name": (await _names(db, Extension)).get(number, ""),
        "calls_since": await _first(db, CallRecord.start),
        "made": sum(r["count"] for r in results),
        "made_answered": taken,
        "received": received,
        "missed": missed_calls,
        "not_taken": missed_calls + colleagues,
        "talk": seconds,
        "talk_average": round(seconds / (taken + received)) if taken + received else None,
        "results": sorted(results, key=lambda r: (r["direction"], -r["count"])),
        "sources": sorted(sources, key=lambda r: -r["count"]),
        "days": [{"date": date.fromisoformat(d)} | n for d, n in days.items()],
    }


async def answer_target(db: AsyncSession) -> int:
    row = await db.get(AppSetting, TARGET_KEY)
    value = row.value if row else None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return TARGET_DEFAULT


def validate_target(seconds: int) -> int:
    if not TARGET_MIN <= seconds <= TARGET_MAX:
        raise AppError(
            422, "report.invalid_target", f"Seconds between {TARGET_MIN} and {TARGET_MAX}"
        )
    return seconds


async def _first(db: AsyncSession, column) -> datetime | None:
    return await db.scalar(select(func.min(column)))


async def _names(db: AsyncSession, model) -> dict[str, str]:
    label = model.display_name if model is Extension else model.name
    return {number: name for number, name in await db.execute(select(model.number, label))}


async def build(db: AsyncSession, period: Period) -> Report:
    await _tune(db)
    days = {d.isoformat(): dict.fromkeys(COUNTS, 0) for d in period.days}
    totals = dict.fromkeys(COUNTS, 0)
    hours, extensions = [], []
    lost = dict.fromkeys(LOST, 0)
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
        elif kind == "lost":
            lost[key] = values[0]
        else:
            extensions.append(
                {"number": key, "name": names.get(key, "")}
                | dict(zip(EXTENSION_COUNTS, values[:5], strict=True))
            )
    target = await answer_target(db)
    queue_totals, queues = await _queues(db, period, target)
    return Report(
        period=period,
        totals=totals,
        days=[{"date": date.fromisoformat(d)} | counts for d, counts in sorted(days.items())],
        hours=sorted(hours, key=lambda h: (h["weekday"], h["hour"])),
        extensions=sorted(extensions, key=lambda e: (len(e["number"]), e["number"])),
        lost=lost,
        queue_totals=queue_totals,
        queues=queues,
        target=target,
        calls_since=await _first(db, CallRecord.start),
        queues_since=await _first(db, QueueEvent.time),
    )

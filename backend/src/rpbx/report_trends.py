"""Trends of the manager's report: busy hours, answer rate by week and month, answers within the
target per day, length of conversations and a comparison of the queue members.

Without a queue, hours and lengths are those of the incoming calls and the answer rate is the one of
the summary page; days and members count the calls of all queues, each call once. With a queue,
everything is about the calls that entered it. Every count has a filter of the call list.
"""

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Integer, String, case, cast, func, literal, null, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import queue_calls, shamsi
from rpbx.call_records import CallFilter, calls_query
from rpbx.models import CallQueue, CallRecord, Extension, QueueEvent
from rpbx.reports import Period, answer_target, first_time, names_of, queue_visits

# The lengths of conversations are shown in these steps (seconds; the last one has no end).
TALK_STEPS = (0, 60, 180, 300, 600)
WEEKS, MONTHS = 8, 12
SCALES = ("weeks", "months")


def _step(seconds, steps: tuple[int, ...]):
    found = case(*((seconds >= s, i) for i, s in reversed(list(enumerate(steps)))), else_=0)
    return cast(found, Integer)


def _today(zone: str) -> date:
    return datetime.now(ZoneInfo(zone)).date()


def _weekdays(period: Period, since: datetime | None, today: date) -> dict[int, int]:
    """How often each weekday (1 = Monday) is in the days something can be known about."""
    counts = dict.fromkeys(range(1, 8), 0)
    if since:
        first = since.astimezone(ZoneInfo(period.zone)).date()
        for day in period.days:
            if first <= day <= today:
                counts[day.isoweekday()] += 1
    return counts


async def trends(db: AsyncSession, period: Period, queue: str = "") -> dict:
    """The charts of one period. ``queue``: a queue number, or nothing for all calls."""
    raw = queue_visits(period, queue or queue_calls.ANY).cte("raw").prefix_with("MATERIALIZED")
    best = raw if queue else queue_calls.one_per_call(raw).cte("best").prefix_with("MATERIALIZED")
    v = best.c
    if queue:
        calls = select(v.start, v.talk, v.outcome).where(v.outcome != "refused").subquery().c
        answered = calls.outcome == "answered"
    else:
        where = CallFilter(
            start_from=period.start, start_to=period.end, direction="inbound", counted=True
        )
        calls = calls_query(where).order_by(None).cte("calls").prefix_with("MATERIALIZED").c
        answered = calls.result == "answered"
    target = await answer_target(db)
    local = func.timezone(period.zone, calls.start)
    weekday, hour = (cast(func.extract(p, local), Integer) for p in ("isodow", "hour"))
    day = func.to_char(func.timezone(period.zone, v.start), "YYYY-MM-DD")
    length = _step(calls.talk, TALK_STEPS)
    missed = queue_calls.not_picked_up(raw, period.start, period.end).subquery().c
    nothing = cast(null(), Integer)
    taken = v.outcome == "answered"

    def part(kind: str, key, *numbers):
        row = select(literal(kind, String).label("kind"), cast(key, String).label("key"), *numbers)
        return row.add_columns(*[nothing] * (4 - len(numbers)))

    rows = await db.execute(
        union_all(
            part("hour", weekday, hour, func.count()).group_by(weekday, hour),
            part("length", length, func.count()).where(answered).group_by(length),
            part("day", day, func.count(), func.count().filter(v.wait < target))
            .where(taken)
            .group_by(day),
            part(
                "member",
                v.member,
                func.count(),
                cast(func.sum(v.talk), Integer),
                cast(func.sum(v.ring), Integer),
                func.count(v.ring),
            )
            .where(taken)
            .group_by(v.member),
            part("rang", missed.member, func.count(missed.call_key.distinct())).group_by(
                missed.member
            ),
            part("queue", raw.c.queue).group_by(raw.c.queue),
        )
    )
    hours, members, seen = [], {}, set()
    days = {d.isoformat(): {"answered": 0, "in_target": 0} for d in period.days}
    lengths = [
        {"start": s, "end": e, "count": 0}
        for s, e in zip(TALK_STEPS, (*TALK_STEPS[1:], None), strict=True)
    ]
    empty = {"answered": 0, "not_picked_up": 0, "talk_average": None, "ring_average": None}
    for kind, key, a, b, c, d in rows:
        if kind == "hour":
            hours.append({"weekday": int(key), "hour": a, "count": b})
        elif kind == "length":
            lengths[int(key)]["count"] = a
        elif kind == "day":
            days[key] = {"answered": a, "in_target": b}
        elif kind == "queue":
            seen.add(key)
        else:
            member = members.setdefault(key, dict(empty))
            if kind == "rang":
                member["not_picked_up"] = a
            else:
                member["answered"] = a
                member["talk_average"] = round(b / a)
                member["ring_average"] = round(c / d) if d else None
    calls_since = await first_time(db, CallRecord.start)
    queues_since = await first_time(db, QueueEvent.time)
    names = await names_of(db, Extension)
    queues = await names_of(db, CallQueue)
    queues = dict.fromkeys(seen, "") | queues
    people = [{"number": n, "name": names.get(n, "")} | m for n, m in members.items()]
    return {
        "queue": queue,
        "queues": [{"number": n, "name": name} for n, name in sorted(queues.items())],
        "target": target,
        "today": _today(period.zone),
        "calls_since": calls_since,
        "queues_since": queues_since,
        "hours": sorted(hours, key=lambda h: (h["weekday"], h["hour"])),
        "weekdays": _weekdays(period, queues_since if queue else calls_since, _today(period.zone)),
        "lengths": lengths,
        "days": [{"date": date.fromisoformat(d)} | n for d, n in days.items()],
        "answered": sum(d["answered"] for d in days.values()),
        # By name, so that the table is no ranking by accident.
        "members": sorted(people, key=lambda m: (not m["name"], m["name"].casefold(), m["number"])),
    }


def _month_start(day: date, persian: bool) -> date:
    return day - timedelta(days=(shamsi.from_gregorian(day)[2] if persian else day.day) - 1)


def spans(last: date, scale: str, persian: bool) -> list[tuple[date, date]]:
    """First and last day of the weeks or months up to the one with ``last``, whole ones. Weeks
    begin on Saturday and months are Shamsi in Persian; else Monday and Gregorian."""
    if scale == "weeks":
        first = last - timedelta(days=(last.weekday() + 2) % 7 if persian else last.weekday())
        weeks = (first - timedelta(weeks=i) for i in reversed(range(WEEKS)))
        return [(w, w + timedelta(days=6)) for w in weeks]
    start = _month_start(last, persian)
    found = []
    following = _month_start(start + timedelta(days=31), persian)
    for _ in range(MONTHS):
        found.append((start, following - timedelta(days=1)))
        start, following = _month_start(start - timedelta(days=1), persian), start
    return found[::-1]


def rates_period(last: date, zone: str, scales: Sequence[str], persian: bool) -> Period:
    """All days of the weeks and months."""
    days = [d for scale in scales for span in spans(last, scale, persian) for d in span]
    return Period(min(days), max(days), zone)


async def rates(
    db: AsyncSession, last: date, zone: str, scales: Sequence[str], persian: bool, queue: str = ""
) -> dict[str, dict]:
    """Answered calls and calls with a known result, per week or month up to ``last``, by scale."""
    period = rates_period(last, zone, scales, persian)
    if queue:
        c = queue_visits(period, queue).cte("calls").prefix_with("MATERIALIZED").c
        counted = c.outcome != "refused"
        answered = c.outcome == "answered"
    else:
        where = CallFilter(
            start_from=period.start, start_to=period.end, direction="inbound", counted=True
        )
        c = calls_query(where).order_by(None).cte("calls").prefix_with("MATERIALIZED").c
        counted = c.result != "unknown"
        answered = c.result == "answered"
    day = func.to_char(func.timezone(zone, c.start), "YYYY-MM-DD")
    rows = await db.execute(
        select(day, func.count().filter(answered), func.count().filter(counted)).group_by(day)
    )
    days = {date.fromisoformat(d): (taken, total) for d, taken, total in rows}
    today = _today(zone)
    since = await first_time(db, QueueEvent.time if queue else CallRecord.start)
    return {
        scale: {
            "scale": scale,
            "since": since,
            "spans": [
                {
                    "first": first,
                    "last": end,
                    "answered": sum(n[0] for d, n in days.items() if first <= d <= end),
                    "total": sum(n[1] for d, n in days.items() if first <= d <= end),
                    "finished": end < today,
                }
                for first, end in spans(last, scale, persian)
            ],
        }
        for scale in scales
    }

"""Call records: one row per call, filters, summary and retention.

Asterisk writes one record per party pair (table cdr, see models/call_record.py), so a call
can have several: one per trunk tried, or after a transfer. They share ``linkedid``. A call
is shown as one row: the record where a person talked longest, else its latest one.
"answered" means that a person (or the provider's side) picked up. Voice menus and queues answer
the call themselves; Asterisk then writes ANSWERED also when the caller hangs up there, but
without a called channel, and NO ANSWER for a phone that only rang. So the result is worked out
here from what is stored, for old records too, and the records stay as Asterisk wrote them.
Records without ``rpbx_direction`` (helper legs) are not calls of their own.

The voice menu path (``rpbx_ivr``) is taken from the call's record with the longest path:
the menus are passed before the call reaches its last party.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Integer,
    Select,
    Text,
    and_,
    case,
    cast,
    delete,
    func,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import array as pg_array
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import queue_calls
from rpbx.call_expr import (
    SERVICE,
    SURVEY,
    answer_expr,
    call_key_expr,
    rank_expr,
    result_expr,
    rung_extension_expr,
    talk_expr,
    target_expr,
)
from rpbx.errors import AppError
from rpbx.menus import MENU_MAX, MENU_MIN
from rpbx.models import AppSetting, CallRecord, CallRecording, QueueEvent, SurveyFollowUp
from rpbx.queues import QUEUE_MAX, QUEUE_MIN
from rpbx.ring_groups import GROUP_MIN

log = logging.getLogger(__name__)

DIRECTIONS = ("internal", "outbound", "inbound")
# answered/no-answer/busy/failed come from Asterisk; voicemail = sent to a mailbox; the others
# are refusals by RaushPBX. service = a call to the PBX itself (echo test, *97, *77); unknown =
# Asterisk answered, but nothing stored says whether a person did.
RESULTS = ("answered", "no-answer", "busy", "failed", "voicemail", "service", "unknown", "denied",
           "limit", "no-route", "invalid")  # fmt: skip
TRUNK_PREFIX = "trunk-"
# A call that reached an extension's phone (or its number) and was not taken there or elsewhere.
MISSED = ("no-answer", "busy", "failed", "voicemail")
# Where an incoming call that no person took was lost: hung up in a queue or a voice menu, nobody
# picked up, a voicemail box, or refused by the PBX (no route, all lines busy, ...).
LOST = ("queue", "menu", "ring", "voicemail", "refused")
# What an extension did with a call. missed: nobody took it; not-taken: also when a colleague did.
ROLES = ("made", "received", "missed", "not-taken")

RETENTION_KEY = "cdr.retention_days"
RETENTION_DEFAULT = 365
RETENTION_MIN = 30
RETENTION_MAX = 3650

# One step of a menu path: menu number, then the keys pressed there (see [rpbx-cdr-menu]).
_STEP_RE = re.compile(r"([0-9]{1,8})((?::(?:[0-9*#]|-))*)")


@dataclass(frozen=True)
class CallFilter:
    start_from: datetime | None = None
    start_to: datetime | None = None
    extension: str | None = None
    number: str | None = None
    direction: str | None = None
    result: str | None = None
    menu: str | None = None
    # The rest is for the numbers of the reports: each leads to the list of its own calls.
    counted: bool = False  # without calls to the PBX itself
    lost: str | None = None  # one of LOST, or "any"
    role: str | None = None  # what ``extension`` did, one of ROLES (or "any")
    via: str | None = None  # the last group or queue on the way; "direct" = none
    weekday: int | None = None  # 1 = Monday, in ``zone``
    hour: int | None = None
    talk_from: int | None = None  # seconds, included
    talk_to: int | None = None  # seconds, not included
    zone: str = "UTC"
    queue: queue_calls.QueueFilter | None = None
    recorded: bool = False  # only calls with a recording that can be played


@dataclass(frozen=True)
class MenuStep:
    number: str
    keys: tuple[str, ...]  # keys pressed in this menu; "-" = no valid key (fallback used)


def parse_menu_path(path: str | None) -> tuple[MenuStep, ...]:
    """``"2000:1/2001:-"`` -> steps. Parts that do not look like a step are left out."""
    steps = []
    for part in (path or "").split("/"):
        m = _STEP_RE.fullmatch(part)
        if m:
            keys = tuple(k for k in m.group(2).split(":") if k)
            steps.append(MenuStep(m.group(1), keys))
    return tuple(steps)


@dataclass(frozen=True)
class Call:
    id: int
    start: datetime | None
    answer: datetime | None
    end: datetime | None
    duration: int
    talk: int
    direction: str
    from_number: str
    to_number: str
    extension: str
    trunk: str
    result: str
    records: int
    menus: tuple[MenuStep, ...] = ()
    key: str = ""  # the same for all records of the call


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _last_step(path):
    """The number of the last menu, group or queue on the way of a call ("" = none)."""
    return func.split_part(func.split_part(func.coalesce(path, ""), "/", -1), ":", 1)


def _between(number, first: int, last: int):
    return and_(func.length(number) == 4, number >= str(first), number <= str(last))


def _via_expr(path):
    step = _last_step(path)
    return case((_between(step, GROUP_MIN, QUEUE_MAX), step), else_="")


def _lost_expr(c):
    step = _last_step(c.menu_path)
    return case(
        (or_(c.direction != "inbound", c.service, c.result.in_(("answered", "unknown"))), None),
        (c.result == "voicemail", "voicemail"),
        (c.result.not_in(MISSED), "refused"),
        (_between(step, QUEUE_MIN, QUEUE_MAX), "queue"),
        (_between(step, MENU_MIN, MENU_MAX), "menu"),
        else_="ring",
    )


def period_where(start_from: datetime | None, start_to: datetime | None) -> list:
    where = [CallRecord.rpbx_direction.is_not(None)]
    if start_from:
        where.append(CallRecord.start >= _aware(start_from))
    if start_to:
        where.append(CallRecord.start < _aware(start_to))
    return where


def calls_of(extension: str, where: list) -> Select:
    """Keys of all calls this extension made or that reached it, also without an answer."""
    return select(call_key_expr()).where(
        *where, or_(CallRecord.rpbx_from == extension, target_expr() == extension)
    )


def _role_where(c, role: str, extension: str):
    if role == "any":
        return true()
    if role == "made":
        return and_(
            c.from_number == extension, c.direction.in_(("internal", "outbound")), ~c.service
        )
    took = and_(c.rung == extension, c.result == "answered")
    to_us = c.direction.in_(("internal", "inbound"))
    if role == "received":
        return and_(to_us, took)
    lost = c.result.in_(MISSED)
    if role == "not-taken":
        lost = or_(lost, and_(c.result == "answered", c.rung.is_distinct_from(extension)))
    return and_(to_us, ~c.service, lost, c.reached)


def calls_query(f: CallFilter) -> Select:
    """One row per call (columns of ``Call`` plus call_end, call_key, rung, service, via, lost
    and reached: the call came to the extension of ``role``),
    filtered, newest first."""
    call_key = call_key_expr()
    where = period_where(f.start_from, f.start_to)
    keys = []
    reached = literal(False)
    if f.role and f.extension:
        keys.append(call_key.in_(calls_of(f.extension, where)))
        ours = and_(
            target_expr() == f.extension,
            CallRecord.rpbx_direction.in_(("internal", "inbound")),
        )
        reached = func.bool_or(func.coalesce(ours, False)).over(partition_by=call_key)
    if f.queue:
        keys.append(call_key.in_(queue_calls.keys(f.queue, where, f.start_from, f.start_to)))
    ranked = (
        select(
            CallRecord.id,
            call_key.label("call_key"),
            rung_extension_expr().label("rung"),
            func.min(CallRecord.start).over(partition_by=call_key).label("start"),
            answer_expr().label("answer"),
            func.max(CallRecord.end).over(partition_by=call_key).label("call_end"),
            talk_expr().label("talk"),
            CallRecord.rpbx_direction.label("direction"),
            func.coalesce(CallRecord.rpbx_from, "").label("from_number"),
            func.coalesce(CallRecord.rpbx_to, "").label("to_number"),
            # Calls to a ring group or queue ring the extension directly.
            func.coalesce(
                func.nullif(CallRecord.rpbx_extension, ""), rung_extension_expr(), ""
            ).label("extension"),
            func.coalesce(CallRecord.rpbx_trunk, "").label("trunk"),
            result_expr().label("result"),
            func.coalesce(SERVICE, False).label("service"),
            func.count().filter(~SURVEY).over(partition_by=call_key).label("records"),
            reached.label("reached"),
            func.first_value(CallRecord.rpbx_ivr)
            .over(
                partition_by=call_key,
                order_by=(func.length(CallRecord.rpbx_ivr).desc().nulls_last(), CallRecord.id),
            )
            .label("menu_path"),
            func.row_number()
            .over(
                partition_by=call_key,
                order_by=(
                    rank_expr(),
                    talk_expr().desc(),
                    CallRecord.id.desc(),
                ),
            )
            .label("rn"),
        )
        .where(*where, *keys)
        .subquery()
    )
    calls = select(
        ranked, _via_expr(ranked.c.menu_path).label("via"), _lost_expr(ranked.c).label("lost")
    )
    calls = calls.where(ranked.c.rn == 1).subquery()
    c = calls.c
    query = select(calls)
    if f.recorded:
        # "@>" and not "= any": only that uses the index.
        query = query.where(
            select(CallRecording.id)
            .where(
                CallRecording.call_ids.contains(pg_array([c.call_key], type_=Text)),
                CallRecording.state != "silent",
            )
            .exists()
        )
    if f.counted:
        query = query.where(~c.service)
    if f.lost:
        query = query.where(c.lost.is_not(None) if f.lost == "any" else c.lost == f.lost)
    if f.via:
        query = query.where(c.via == ("" if f.via == "direct" else f.via))
    local = func.timezone(f.zone, c.start)
    if f.weekday is not None:
        query = query.where(func.extract("isodow", local) == f.weekday)
    if f.hour is not None:
        query = query.where(func.extract("hour", local) == f.hour)
    if f.talk_from is not None:
        query = query.where(c.talk >= f.talk_from)
    if f.talk_to is not None:
        query = query.where(c.talk < f.talk_to)
    if f.direction:
        query = query.where(c.direction == f.direction)
    if f.result == "service":
        query = query.where(c.service)  # also a refused *77
    elif f.result:
        query = query.where(c.result == f.result, ~c.service)
    if f.extension and f.role:
        query = query.where(_role_where(c, f.role, f.extension))
    elif f.extension:
        query = query.where(
            or_(
                c.extension == f.extension, c.from_number == f.extension, c.to_number == f.extension
            )
        )
    if f.menu:
        # The menu number as a whole step: 2000 matches "2000:1/2001" but not "20001".
        query = query.where(c.menu_path.regexp_match(f"(^|/){re.escape(f.menu)}(:|/|$)"))
    if f.number:
        query = query.where(
            or_(
                c.from_number.contains(f.number, autoescape=True),
                c.to_number.contains(f.number, autoescape=True),
            )
        )
    return query.order_by(c.start.desc().nulls_last(), c.id.desc())


def _call(row) -> Call:
    start, end = row.start, row.call_end
    duration = int((end - start).total_seconds()) if start and end else 0
    trunk = row.trunk
    return Call(
        id=row.id,
        start=start,
        answer=row.answer,
        end=end,
        duration=max(duration, 0),
        talk=row.talk,
        direction=row.direction,
        from_number=row.from_number,
        to_number=row.to_number,
        extension=row.extension,
        trunk=trunk[len(TRUNK_PREFIX) :] if trunk.startswith(TRUNK_PREFIX) else trunk,
        result=row.result,
        records=row.records,
        menus=parse_menu_path(row.menu_path),
        key=row.call_key,
    )


async def list_calls(
    db: AsyncSession, f: CallFilter, page: int, page_size: int
) -> tuple[list[Call], int]:
    query = calls_query(f)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = await db.execute(query.offset((page - 1) * page_size).limit(page_size))
    return [_call(r) for r in rows], total


async def all_calls(db: AsyncSession, f: CallFilter, limit: int) -> list[Call]:
    rows = await db.execute(calls_query(f).limit(limit))
    return [_call(r) for r in rows]


COUNTS = ("total", "answered", "inbound", "outbound", "internal", "inbound_missed", "unknown",
          "service", "inbound_answered", "outbound_answered")  # fmt: skip


def count_columns(c) -> list:
    """The counts of ``COUNTS`` over rows of ``calls_query``. Calls to the PBX itself (echo test,
    voicemail box, recording a sound) are only in ``service``."""
    real = ~c.service
    return [
        func.count().filter(real),
        func.count().filter(real, c.result == "answered"),
        func.count().filter(real, c.direction == "inbound"),
        func.count().filter(real, c.direction == "outbound"),
        func.count().filter(real, c.direction == "internal"),
        func.count().filter(
            real, c.direction == "inbound", c.result.not_in(("answered", "unknown"))
        ),
        func.count().filter(real, c.result == "unknown"),
        func.count().filter(c.service),
        func.count().filter(real, c.direction == "inbound", c.result == "answered"),
        func.count().filter(real, c.direction == "outbound", c.result == "answered"),
    ]


async def summary(db: AsyncSession, f: CallFilter) -> dict[str, int]:
    calls = calls_query(f).subquery()
    row = (await db.execute(select(*count_columns(calls.c)).select_from(calls))).one()
    return dict(zip(COUNTS, (int(v) for v in row), strict=True))


async def day_by_hours(db: AsyncSession, day: date, zone: str) -> dict:
    """Calls of one day in the PBX's time zone: counts like ``summary``, and per hour."""
    tz = ZoneInfo(zone)
    f = CallFilter(
        start_from=datetime.combine(day, time.min, tz),
        start_to=datetime.combine(day + timedelta(days=1), time.min, tz),
    )
    calls = calls_query(f).subquery()
    c = calls.c
    hour = cast(func.extract("hour", func.timezone(zone, c.start)), Integer)
    rows = await db.execute(
        select(hour.label("hour"), *count_columns(c))
        .select_from(calls)
        .where(c.start.is_not(None))
        .group_by(hour)
        .order_by(hour)
    )
    hours = [{"hour": int(r[0])} | dict(zip(COUNTS, map(int, r[1:]), strict=True)) for r in rows]
    totals = {k: sum(h[k] for h in hours) for k in COUNTS}
    return totals | {"hours": [h for h in hours if h["total"]]}


async def retention_days(db: AsyncSession) -> int:
    row = await db.get(AppSetting, RETENTION_KEY)
    value = row.value if row else None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return RETENTION_DEFAULT


def validate_retention(days: int) -> int:
    if not RETENTION_MIN <= days <= RETENTION_MAX:
        raise AppError(
            422,
            "cdr.invalid_retention",
            f"Keep call records between {RETENTION_MIN} and {RETENTION_MAX} days",
        )
    return days


async def delete_old(db: AsyncSession, now: datetime | None = None) -> int:
    """Delete records (and queue events) older than the retention setting; returns how many
    records were deleted."""
    days = await retention_days(db)
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    result = await db.execute(delete(CallRecord).where(CallRecord.start < cutoff))
    await db.execute(delete(QueueEvent).where(QueueEvent.time < cutoff))
    await db.execute(
        delete(SurveyFollowUp).where(
            ~select(QueueEvent.id).where(QueueEvent.id == SurveyFollowUp.event_id).exists()
        )
    )
    await db.commit()
    return result.rowcount or 0


async def retention_loop(
    sessionmaker: async_sessionmaker[AsyncSession],
    first_delay: float = 60.0,
    interval: float = 24 * 3600,
) -> None:
    """Delete old call records shortly after start, then once a day (runs in the API)."""
    await asyncio.sleep(first_delay)
    while True:
        try:
            async with sessionmaker() as db:
                deleted = await delete_old(db)
            if deleted:
                log.info("call records: deleted %d older than the retention period", deleted)
        except (SQLAlchemyError, OSError) as exc:
            log.warning("call records: cleanup failed (%s), trying again later", exc)
        await asyncio.sleep(interval)

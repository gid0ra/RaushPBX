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

from sqlalchemy import Integer, Select, Text, and_, case, cast, delete, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx.errors import AppError
from rpbx.models import AppSetting, CallRecord, QueueEvent

log = logging.getLogger(__name__)

DIRECTIONS = ("internal", "outbound", "inbound")
# answered/no-answer/busy/failed come from Asterisk; voicemail = sent to a mailbox; the others
# are refusals by RaushPBX. service = a call to the PBX itself (echo test, *97, *77); unknown =
# Asterisk answered, but nothing stored says whether a person did.
RESULTS = ("answered", "no-answer", "busy", "failed", "voicemail", "service", "unknown", "denied",
           "limit", "no-route", "invalid")  # fmt: skip
TRUNK_PREFIX = "trunk-"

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


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


_ANSWERED = CallRecord.disposition == "ANSWERED"
_PICKED_UP = and_(
    _ANSWERED, func.coalesce(CallRecord.dstchannel, "") != "", CallRecord.rpbx_result.is_(None)
)
_SERVICE = and_(
    CallRecord.rpbx_direction == "internal",
    or_(CallRecord.rpbx_to == "600", CallRecord.rpbx_to.startswith("*")),
)


def _result_expr():
    return case(
        (_PICKED_UP, "answered"),
        (CallRecord.rpbx_result.is_not(None), CallRecord.rpbx_result),
        (and_(_ANSWERED, _SERVICE), "service"),
        # Only a menu, group or queue took the call: no phone is in the record.
        (and_(_ANSWERED, func.coalesce(CallRecord.rpbx_ivr, "") != ""), "no-answer"),
        (_ANSWERED, "unknown"),
        (CallRecord.disposition == "NO ANSWER", "no-answer"),
        (CallRecord.disposition == "BUSY", "busy"),
        else_="failed",
    )


def _rank_expr():
    """Which record of a call tells its result: the lowest."""
    return case(
        (_PICKED_UP, 0),
        (CallRecord.rpbx_result.is_not(None), 1),
        (and_(_ANSWERED, _SERVICE), 2),
        (~_ANSWERED, 3),
        else_=4,
    )


def _answer_expr():
    """When a person (or voicemail) picked up; nothing for calls nobody took."""
    picked_up = func.to_timestamp(CallRecord.rpbx_picked_up)
    return case(
        # A record after a transfer still has the time of the first pick-up: the later one counts.
        (_PICKED_UP, func.greatest(CallRecord.answer, picked_up)),
        (or_(_result_expr().in_(("no-answer", "unknown")), ~_ANSWERED), None),
        else_=CallRecord.answer,
    )


def _talk_expr():
    since_pick_up = cast(func.extract("epoch", CallRecord.end - _answer_expr()), Integer)
    return case(
        (_answer_expr().is_(None), 0),
        (
            and_(_PICKED_UP, CallRecord.rpbx_picked_up.is_not(None)),
            func.greatest(func.coalesce(since_pick_up, 0), 0),
        ),
        else_=func.coalesce(CallRecord.billsec, 0),
    )


def call_key_expr():
    """The records of one call have the same value here."""
    return func.coalesce(CallRecord.linkedid, CallRecord.uniqueid, cast(CallRecord.id, Text))


def rung_extension_expr():
    """The extension whose phone was called: from the channel PJSIP/<number>-... (nothing for a
    trunk). Without a regular expression: those took most of the time of a report."""
    name = func.split_part(func.split_part(CallRecord.dstchannel, "/", 2), "-", 1)
    is_number = and_(name != "", func.translate(name, "0123456789", "") == "")
    return case((and_(CallRecord.dstchannel.startswith("PJSIP/"), is_number), name))


def calls_query(f: CallFilter) -> Select:
    """One row per call (columns of ``Call`` plus call_end, call_key and rung), filtered, newest
    first."""
    call_key = call_key_expr()
    where = [CallRecord.rpbx_direction.is_not(None)]
    if f.start_from:
        where.append(CallRecord.start >= _aware(f.start_from))
    if f.start_to:
        where.append(CallRecord.start < _aware(f.start_to))
    ranked = (
        select(
            CallRecord.id,
            call_key.label("call_key"),
            rung_extension_expr().label("rung"),
            func.min(CallRecord.start).over(partition_by=call_key).label("start"),
            _answer_expr().label("answer"),
            func.max(CallRecord.end).over(partition_by=call_key).label("call_end"),
            _talk_expr().label("talk"),
            CallRecord.rpbx_direction.label("direction"),
            func.coalesce(CallRecord.rpbx_from, "").label("from_number"),
            func.coalesce(CallRecord.rpbx_to, "").label("to_number"),
            # Calls to a ring group or queue ring the extension directly.
            func.coalesce(
                func.nullif(CallRecord.rpbx_extension, ""), rung_extension_expr(), ""
            ).label("extension"),
            func.coalesce(CallRecord.rpbx_trunk, "").label("trunk"),
            _result_expr().label("result"),
            func.count().over(partition_by=call_key).label("records"),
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
                    _rank_expr(),
                    _talk_expr().desc(),
                    CallRecord.id.desc(),
                ),
            )
            .label("rn"),
        )
        .where(*where)
        .subquery()
    )
    c = ranked.c
    query = select(ranked).where(c.rn == 1)
    if f.direction:
        query = query.where(c.direction == f.direction)
    if f.result:
        query = query.where(c.result == f.result)
    if f.extension:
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


async def summary(db: AsyncSession, f: CallFilter) -> dict[str, int]:
    calls = calls_query(f).subquery()
    c = calls.c
    row = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(c.result == "answered"),
                func.count().filter(c.direction == "inbound"),
                func.count().filter(c.direction == "outbound"),
                func.count().filter(c.direction == "internal"),
                func.count().filter(
                    c.direction == "inbound", c.result.not_in(("answered", "unknown"))
                ),
                func.count().filter(c.result == "unknown"),
            ).select_from(calls)
        )
    ).one()
    keys = ("total", "answered", "inbound", "outbound", "internal", "inbound_missed", "unknown")
    return dict(zip(keys, (int(v) for v in row), strict=True))


async def day_by_hours(db: AsyncSession, day: date, zone: str) -> dict:
    """Calls of one day in the PBX's time zone: counts like ``summary``, and per hour."""
    tz = ZoneInfo(zone)
    f = CallFilter(
        start_from=datetime.combine(day, time.min, tz),
        start_to=datetime.combine(day + timedelta(days=1), time.min, tz),
    )
    calls = calls_query(f).subquery()
    c = calls.c
    answered = c.result == "answered"
    missed = and_(c.direction == "inbound", c.result.not_in(("answered", "unknown")))
    hour = cast(func.extract("hour", func.timezone(zone, c.start)), Integer)
    rows = await db.execute(
        select(
            hour.label("hour"),
            func.count(),
            func.count().filter(answered),
            func.count().filter(missed),
            func.count().filter(c.direction == "inbound"),
            func.count().filter(c.direction == "outbound"),
            func.count().filter(c.direction == "internal"),
            func.count().filter(c.result == "unknown"),
        )
        .select_from(calls)
        .where(c.start.is_not(None))
        .group_by(hour)
        .order_by(hour)
    )
    keys = ("total", "answered", "inbound_missed", "inbound", "outbound", "internal", "unknown")
    hours = [{"hour": int(r[0])} | dict(zip(keys, map(int, r[1:]), strict=True)) for r in rows]
    return {k: sum(h[k] for h in hours) for k in keys} | {"hours": hours}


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

"""Call records: one row per call, filters, summary and retention.

Asterisk writes one record per party pair (table cdr, see models/call_record.py), so a call
can have several: one per trunk tried, or after a transfer. They share ``linkedid``. A call
is shown as one row: its answered record with the longest talk time, else its latest one.
Records without ``rpbx_direction`` (helper legs) are not calls of their own.

The voice menu path (``rpbx_ivr``) is taken from the call's record with the longest path:
the menus are passed before the call reaches its last party.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, Text, case, cast, delete, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx.errors import AppError
from rpbx.models import AppSetting, CallRecord

log = logging.getLogger(__name__)

DIRECTIONS = ("internal", "outbound", "inbound")
# answered/no-answer/busy/failed come from Asterisk; voicemail = sent to a mailbox; the others
# are refusals by RaushPBX.
RESULTS = ("answered", "no-answer", "busy", "failed", "voicemail", "denied", "limit", "no-route",
           "invalid")  # fmt: skip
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


def _result_expr():
    return func.coalesce(
        CallRecord.rpbx_result,
        case(
            (CallRecord.disposition == "ANSWERED", "answered"),
            (CallRecord.disposition == "NO ANSWER", "no-answer"),
            (CallRecord.disposition == "BUSY", "busy"),
            else_="failed",
        ),
    )


def calls_query(f: CallFilter) -> Select:
    """One row per call (columns of ``Call`` plus call_end), filtered, newest first."""
    call_key = func.coalesce(CallRecord.linkedid, CallRecord.uniqueid, cast(CallRecord.id, Text))
    where = [CallRecord.rpbx_direction.is_not(None)]
    if f.start_from:
        where.append(CallRecord.start >= _aware(f.start_from))
    if f.start_to:
        where.append(CallRecord.start < _aware(f.start_to))
    ranked = (
        select(
            CallRecord.id,
            func.min(CallRecord.start).over(partition_by=call_key).label("start"),
            CallRecord.answer,
            func.max(CallRecord.end).over(partition_by=call_key).label("call_end"),
            func.coalesce(CallRecord.billsec, 0).label("talk"),
            CallRecord.rpbx_direction.label("direction"),
            func.coalesce(CallRecord.rpbx_from, "").label("from_number"),
            func.coalesce(CallRecord.rpbx_to, "").label("to_number"),
            # Calls to a ring group or queue ring the extension directly: the extension that
            # was rung comes from the called channel (PJSIP/<number>-...).
            func.coalesce(
                func.nullif(CallRecord.rpbx_extension, ""),
                func.substring(CallRecord.dstchannel, r"^PJSIP/([0-9]{1,8})-"),
                "",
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
                    case((CallRecord.disposition == "ANSWERED", 0), else_=1),
                    CallRecord.billsec.desc().nulls_last(),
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
                func.count().filter(c.direction == "inbound", c.result != "answered"),
            ).select_from(calls)
        )
    ).one()
    keys = ("total", "answered", "inbound", "outbound", "internal", "inbound_missed")
    return dict(zip(keys, (int(v) for v in row), strict=True))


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
    """Delete records older than the retention setting; returns how many were deleted."""
    days = await retention_days(db)
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    result = await db.execute(delete(CallRecord).where(CallRecord.start < cutoff))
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

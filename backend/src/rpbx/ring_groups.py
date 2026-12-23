"""Ring groups: validation, and who uses a destination (for refusing deletes)."""

import re
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.call_settings import inbound_default
from rpbx.errors import AppError
from rpbx.menus import destinations as menu_destinations
from rpbx.models import CallQueue, Extension, InboundRoute, Menu, RingGroup

GROUP_MIN = 2100
GROUP_MAX = 2199
STRATEGIES = ("ringall", "hunt")
RING_TIME_MIN, RING_TIME_MAX = 5, 120
MAX_MEMBERS = 20

_DIGITS_RE = re.compile(r"^[0-9]{1,8}\Z")


def validate_number(value: str) -> str:
    value = (value or "").strip()
    if not _DIGITS_RE.match(value) or not GROUP_MIN <= int(value) <= GROUP_MAX:
        raise AppError(422, "group.invalid_number", f"Ring group number: {GROUP_MIN}-{GROUP_MAX}")
    return value


def validate_strategy(value: str) -> str:
    if value not in STRATEGIES:
        raise AppError(422, "group.invalid_strategy", "Strategy: ringall or hunt")
    return value


def validate_ring_time(value: int) -> int:
    if type(value) is not int or not RING_TIME_MIN <= value <= RING_TIME_MAX:
        raise AppError(
            422, "group.invalid_ring_time", f"Ring time: {RING_TIME_MIN}-{RING_TIME_MAX} seconds"
        )
    return value


async def clean_members(db: AsyncSession, members: Any) -> list[str]:
    """1-20 different extensions that exist, in ring order."""
    if not isinstance(members, list) or not 1 <= len(members) <= MAX_MEMBERS:
        raise AppError(422, "group.invalid_members", f"Members: 1-{MAX_MEMBERS} extensions")
    out: list[str] = []
    for m in members:
        number = str(m).strip()
        if not _DIGITS_RE.match(number) or number in out:
            raise AppError(422, "group.invalid_members", "Each member once, as an extension number")
        out.append(number)
    known = set(await db.scalars(select(Extension.number).where(Extension.number.in_(out))))
    missing = [n for n in out if n not in known]
    if missing:
        raise AppError(
            422, "destination.unknown_extension", f"Extension {', '.join(missing)} does not exist"
        )
    return out


def _points_at(dest: dict | None, kind: str, target: str) -> bool:
    return bool(dest) and dest.get("type") == kind and dest.get("target") == target


async def destination_users(
    db: AsyncSession,
    kind: str,
    target: str,
    *,
    skip_menu: str = "",
    skip_group: str = "",
    skip_queue: str = "",
) -> list[str]:
    """What sends calls to destination ``kind``/``target``: voice menus, ring group and queue
    fallbacks, inbound routes (also outside office hours) and the default for other inbound
    calls. Returned as readable names such as "menu 2000"; the menu, group or queue being
    deleted itself (``skip_menu``, ``skip_group``, ``skip_queue``) is left out."""
    users = [
        f"menu {m.number}"
        for m in await db.scalars(select(Menu).order_by(Menu.number))
        if m.number != skip_menu and any(_points_at(d, kind, target) for d in menu_destinations(m))
    ]
    users += [
        f"ring group {g.number}"
        for g in await db.scalars(select(RingGroup).order_by(RingGroup.number))
        if g.number != skip_group and _points_at(g.fallback, kind, target)
    ]
    users += [
        f"queue {q.number}"
        for q in await db.scalars(select(CallQueue).order_by(CallQueue.number))
        if q.number != skip_queue and _points_at(q.fallback, kind, target)
    ]
    dids = await db.scalars(
        select(InboundRoute.did)
        .where(
            or_(
                and_(
                    InboundRoute.destination["type"].astext == kind,
                    InboundRoute.destination["target"].astext == target,
                ),
                and_(
                    InboundRoute.closed_destination["type"].astext == kind,
                    InboundRoute.closed_destination["target"].astext == target,
                ),
            )
        )
        .order_by(InboundRoute.did)
    )
    users += [f"inbound route {did}" for did in dids]
    if _points_at(await inbound_default(db), kind, target):
        users.append("the default for other inbound calls")
    return users


async def groups_using_extension(db: AsyncSession, number: str) -> list[str]:
    """Ring groups that ring extension ``number`` or send unanswered calls to it."""
    return [
        g.number
        for g in await db.scalars(select(RingGroup).order_by(RingGroup.number))
        if number in g.members or _points_at(g.fallback, "extension", number)
    ]


async def queues_using_extension(db: AsyncSession, number: str) -> list[str]:
    """Queues with extension ``number`` as a member or fallback."""
    return [
        q.number
        for q in await db.scalars(select(CallQueue).order_by(CallQueue.number))
        if number in q.members or _points_at(q.fallback, "extension", number)
    ]

"""Voice menus (IVR): validation of menus and of destinations.

A destination is ``{"type": ..., "target": ...}``:

- ``extension``: ring an extension (target = its number)
- ``menu``: go to a voice menu (target = its number)
- ``group``: ring a ring group (target = its number)
- ``queue``: put the caller in a call queue (target = its number)
- ``hangup``: end the call
- ``repeat``: play the menu again (menu keys only)

Inbound routes use the same destinations (without ``repeat``).
"""

import re
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.errors import AppError
from rpbx.models import CallQueue, Extension, InboundRoute, Menu, RingGroup, Sound

MENU_MIN = 2000
MENU_MAX = 2099
KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#")
DEST_TYPES = ("extension", "menu", "group", "queue", "voicemail", "hangup", "repeat")
TIMEOUT_MIN, TIMEOUT_MAX = 1, 30
TRIES_MIN, TRIES_MAX = 1, 5

_DIGITS_RE = re.compile(r"^[0-9]{1,8}\Z")


def validate_number(value: str) -> str:
    value = (value or "").strip()
    if not _DIGITS_RE.match(value) or not MENU_MIN <= int(value) <= MENU_MAX:
        raise AppError(422, "menu.invalid_number", f"Menu number: {MENU_MIN}-{MENU_MAX}")
    return value


def validate_range(value: int, low: int, high: int, code: str, what: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise AppError(422, code, f"{what}: {low}-{high}")
    return value


def clean_destination(value: Any, *, allow_repeat: bool) -> dict[str, str]:
    """Shape check only (no database): {"type"} or {"type", "target"}."""
    if not isinstance(value, dict) or value.get("type") not in DEST_TYPES:
        raise AppError(
            422,
            "destination.invalid",
            "Destination: extension, menu, ring group, queue, voicemail or hang up",
        )
    kind = value["type"]
    if kind == "repeat" and not allow_repeat:
        raise AppError(422, "destination.invalid", "Repeat is only possible in a menu")
    if kind in ("hangup", "repeat"):
        return {"type": kind}
    target = str(value.get("target") or "").strip()
    if not _DIGITS_RE.match(target):
        raise AppError(422, "destination.invalid", "Destination: a number is missing")
    return {"type": kind, "target": target}


async def check_destination(
    db: AsyncSession, dest: dict[str, str], *, own_menu: str | None = None
) -> None:
    """The extension, menu, ring group or queue a destination points at must exist. ``own_menu`` is
    the number of the menu being saved (it may point at itself)."""
    kind, target = dest["type"], dest.get("target")
    if kind == "extension" and not await db.scalar(
        select(Extension.id).where(Extension.number == target)
    ):
        raise AppError(422, "destination.unknown_extension", f"Extension {target} does not exist")
    if (
        kind == "menu"
        and target != own_menu
        and not await db.scalar(select(Menu.id).where(Menu.number == target))
    ):
        raise AppError(422, "destination.unknown_menu", f"Voice menu {target} does not exist")
    if kind == "group" and not await db.scalar(
        select(RingGroup.id).where(RingGroup.number == target)
    ):
        raise AppError(422, "destination.unknown_group", f"Ring group {target} does not exist")
    if kind == "queue" and not await db.scalar(
        select(CallQueue.id).where(CallQueue.number == target)
    ):
        raise AppError(422, "destination.unknown_queue", f"Queue {target} does not exist")
    if kind == "voicemail" and not await db.scalar(
        select(Extension.id).where(Extension.number == target, Extension.voicemail)
    ):
        raise AppError(422, "destination.unknown_voicemail", f"Extension {target} has no voicemail")


def clean_options(options: Any) -> list[dict[str, str]]:
    if not isinstance(options, list) or len(options) > len(KEYS):
        raise AppError(422, "menu.invalid_options", "One destination per key at most")
    seen: set[str] = set()
    out = []
    for opt in options:
        key = str(opt.get("key", "")) if isinstance(opt, dict) else ""
        if key not in KEYS:
            raise AppError(422, "menu.invalid_key", "Keys: 0-9, * and #")
        if key in seen:
            raise AppError(422, "menu.duplicate_key", f"Key {key} is used twice")
        seen.add(key)
        out.append({"key": key, **clean_destination(opt, allow_repeat=True)})
    out.sort(key=lambda o: KEYS.index(o["key"]))
    return out


async def check_sound(db: AsyncSession, sound_id: int | None) -> int | None:
    if sound_id is None:
        return None
    if await db.get(Sound, sound_id) is None:
        raise AppError(422, "menu.unknown_sound", f"Sound {sound_id} does not exist")
    return sound_id


def destinations(menu: Menu) -> list[dict[str, str]]:
    return [*menu.options, menu.fallback]


async def menus_using_menu(db: AsyncSession, number: str) -> list[str]:
    """Numbers of the other menus that send calls to menu ``number``."""
    rows = await db.scalars(select(Menu).where(Menu.number != number))
    return sorted(
        m.number
        for m in rows
        if any(d.get("type") == "menu" and d.get("target") == number for d in destinations(m))
    )


async def inbound_using_menu(db: AsyncSession, number: str) -> list[str]:
    """Numbers (DIDs) of the inbound routes that send calls to menu ``number``, during or
    outside office hours."""
    rows = await db.scalars(
        select(InboundRoute.did).where(
            or_(
                and_(
                    InboundRoute.destination["type"].astext == "menu",
                    InboundRoute.destination["target"].astext == number,
                ),
                and_(
                    InboundRoute.closed_destination["type"].astext == "menu",
                    InboundRoute.closed_destination["target"].astext == number,
                ),
            )
        )
    )
    return sorted(rows)


async def menus_using_sound(db: AsyncSession, sound_id: int) -> list[str]:
    rows = await db.scalars(
        select(Menu.number).where(
            (Menu.greeting_sound_id == sound_id) | (Menu.invalid_sound_id == sound_id)
        )
    )
    return sorted(rows)


async def menus_using_extension(db: AsyncSession, number: str) -> list[str]:
    rows = await db.scalars(select(Menu))
    return sorted(
        m.number
        for m in rows
        if any(d.get("type") == "extension" and d.get("target") == number for d in destinations(m))
    )

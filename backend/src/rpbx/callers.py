"""Who may call an extension, and where everybody else goes (``Extension.callers``).

None = everybody. Otherwise::

    {"extensions": ["1002"], "groups": ["2100"],   who may call: these, and the members of these
     "other": place,                               where everybody else goes
     "outside": None | {"type": "allow"} | place}  calls from outside: as everybody else, let
                                                   through, or a place of their own

A place is ``{"type": "extension", "target": "1002"}``, ``{"type": "voicemail"}`` (the mailbox of
the extension itself) or ``{"type": "announcement"}``, with a sound id as the target for an own one.
Asterisk checks it in the dialplan ([rpbx-caller] in the template), also while the API is down.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.errors import AppError
from rpbx.models import CallQueue, CallRecord, Extension, QueueEvent, RingGroup, Sound

MAX_CHOSEN = 200
REDIRECTED = "RPBXREDIRECTED"  # in the queue log, see QueueEvent
PLACE_TYPES = ("extension", "voicemail", "announcement")
_DIGITS_RE = re.compile(r"^[0-9]{1,8}\Z")


def _invalid(message: str) -> AppError:
    return AppError(422, "callers.invalid", message)


def _numbers(value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_CHOSEN:
        raise _invalid(f"Who may call: at most {MAX_CHOSEN} extensions and {MAX_CHOSEN} groups")
    numbers = {str(v).strip() for v in value}
    if not all(_DIGITS_RE.match(n) for n in numbers):
        raise _invalid("Who may call: numbers of extensions and ring groups")
    return sorted(numbers)


async def _place(db: AsyncSession, value: Any, number: str, voicemail: bool) -> dict[str, str]:
    if not isinstance(value, dict) or value.get("type") not in PLACE_TYPES:
        raise _invalid("Other callers go to an extension, to voicemail or hear an announcement")
    kind, target = value["type"], str(value.get("target") or "").strip()
    if kind == "voicemail":
        if not voicemail:
            raise AppError(
                422, "callers.no_voicemail", f"Extension {number} has no voicemail for its callers"
            )
        return {"type": kind}
    if kind == "announcement" and not target:
        return {"type": kind}
    if not _DIGITS_RE.match(target):
        raise _invalid("Other callers: the extension is missing")
    if kind == "announcement":
        if await db.get(Sound, int(target)) is None:
            raise AppError(422, "callers.unknown_sound", f"Sound {target} does not exist")
        return {"type": kind, "target": str(int(target))}
    if target == number:
        raise AppError(422, "callers.place_self", "Other callers need another extension")
    if not await db.scalar(select(Extension.id).where(Extension.number == target)):
        raise AppError(422, "destination.unknown_extension", f"Extension {target} does not exist")
    return {"type": kind, "target": target}


async def _all_exist(db: AsyncSession, table, numbers: list[str], code: str, what: str) -> None:
    known = set(await db.scalars(select(table.number).where(table.number.in_(numbers))))
    if missing := [n for n in numbers if n not in known]:
        raise AppError(422, code, f"{what} {', '.join(missing)} does not exist")


async def clean(
    db: AsyncSession, value: dict[str, Any] | None, *, number: str, voicemail: bool
) -> dict[str, Any] | None:
    """The checked value for extension ``number``; ``voicemail``: it has a mailbox."""
    if value is None:
        return None
    extensions = [n for n in _numbers(value.get("extensions") or []) if n != number]
    groups = _numbers(value.get("groups") or [])
    await _all_exist(db, Extension, extensions, "destination.unknown_extension", "Extension")
    await _all_exist(db, RingGroup, groups, "destination.unknown_group", "Ring group")
    outside = value.get("outside")
    if outside is not None:
        if isinstance(outside, dict) and outside.get("type") == "allow":
            outside = {"type": "allow"}
        else:
            outside = await _place(db, outside, number, voicemail)
    return {
        "extensions": extensions,
        "groups": groups,
        "other": await _place(db, value.get("other"), number, voicemail),
        "outside": outside,
    }


async def check_no_queue(db: AsyncSession, number: str) -> None:
    """A queue rings its members without a check for each caller, so a restricted extension
    cannot be one."""
    queues = [
        q.number
        for q in await db.scalars(select(CallQueue).order_by(CallQueue.number))
        if number in q.members
    ]
    if queues:
        raise AppError(
            409,
            "callers.in_queue",
            f"Extension {number} is a member of queue {', '.join(queues)}; a queue rings its "
            "members for every caller. Remove it there first",
        )


async def check_members(db: AsyncSession, members: list[str]) -> None:
    """The other side of ``check_no_queue``: the members of a queue that is being saved."""
    limited = await db.scalars(
        select(Extension.number)
        .where(Extension.number.in_(members), Extension.callers.is_not(None))
        .order_by(Extension.number)
    )
    if found := list(limited):
        raise AppError(
            422,
            "queue.restricted_member",
            f"Not everybody may call extension {', '.join(found)}, so it cannot be a member of "
            "a queue",
        )


def places(callers: dict[str, Any] | None) -> list[dict[str, str]]:
    return [p for p in (callers["other"], callers["outside"]) if p] if callers else []


async def using(db: AsyncSession, kind: str, target: str) -> list[str]:
    """Other extensions whose rule names extension, group or sound (``kind``) ``target``, as
    readable names. Deleting it would change who may call them, or a later one with the same
    number would get the right."""
    chosen = {"extension": "extensions", "group": "groups"}.get(kind)
    place = "announcement" if kind == "sound" else kind
    rows = await db.scalars(
        select(Extension).where(Extension.callers.is_not(None)).order_by(Extension.number)
    )
    return [
        f"extension {e.number} (who may call)"
        for e in rows
        if not (kind == "extension" and e.number == target)
        and (
            (chosen and target in e.callers[chosen])
            or {"type": place, "target": target} in places(e.callers)
        )
    ]


@dataclass(frozen=True)
class Redirect:
    """A call to ``extension`` by somebody who may not call it went to ``to``: another extension,
    "voicemail" or "announcement"."""

    extension: str
    to: str


async def of_calls(db: AsyncSession, keys: Collection[str]) -> dict[str, list[Redirect]]:
    """The redirects of these calls (``call_records.Call.key``), in order."""
    if not keys:
        return {}
    records = (
        select(CallRecord.uniqueid, CallRecord.linkedid)
        .where(CallRecord.linkedid.in_(keys))
        .distinct()
        .subquery()
    )
    rows = await db.execute(
        select(records.c.linkedid, QueueEvent.agent, QueueEvent.data1)
        .join_from(QueueEvent, records, records.c.uniqueid == QueueEvent.callid)
        .where(QueueEvent.event == REDIRECTED)
        .order_by(QueueEvent.id)
    )
    found: dict[str, list[Redirect]] = {}
    for key, extension, to in rows:
        found.setdefault(key, []).append(Redirect(extension or "", to or ""))
    return found

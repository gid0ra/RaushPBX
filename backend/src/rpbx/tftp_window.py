"""When a Cisco 79xx phone may fetch its own settings file over TFTP (owner decision, #110).

TFTP has no secret link, so the file with the SIP password (SEP<MAC>.cnf.xml or
SIP<MAC>.cnf) is served only while an admin has opened it in the panel. It closes after
WINDOW_SECONDS, or as soon as all extensions of the phone have registered on Asterisk, whichever
comes first. A disabled extension cannot register and is not waited for. The state lives in Redis,
shared by the API (opens, closes, shows) and rpbx-prov (serves the file, watches registrations).

"Registers" means a REGISTER Asterisk took after the window was opened: when it opens, the
extensions' current contacts (URI and expiry) are noted; a contact that is new, or whose
expiry moved (a fresh REGISTER), counts.
"""

import json
import time
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from redis.asyncio import Redis

from rpbx.status import contact_from_ami

WINDOW_SECONDS = 900
_PREFIX = "rpbx:tftp:window:"


_OWNER_PREFIX = "rpbx:tftp:owner:"


def redis_key(mac: str) -> str:
    return f"{_PREFIX}{mac}"


def owner_key(mac: str) -> str:
    return f"{_OWNER_PREFIX}{mac}"


def mac_of_key(key: str) -> str:
    return key[len(_PREFIX) :]


@dataclass
class Window:
    # The phone's extensions by position, as in the file that may be fetched.
    numbers: list[str | None]
    opened_at: float
    # Contacts of the extensions when the window opened; None = Asterisk could not be asked,
    # so only the time limit closes the window.
    contacts: list[str] | None
    fetched_ip: str | None = None
    fetched_at: float | None = None
    files: list[str] = field(default_factory=list)


def contact_marks(events: list[dict[str, str]], number: str) -> list[str]:
    """One mark per registered contact of the extension: its URI and expiry time."""
    marks = []
    for event in events:
        if contact_from_ami(event)["aor"] == number:
            marks.append(f"{event.get('Uri', '')}|{event.get('ExpirationTime', '')}")
    return sorted(marks)


def missing(
    window: Window, events: list[dict[str, str]], enabled: Collection[str]
) -> list[str] | None:
    """The phone's extensions that have not registered since the window opened; those that are not
    ``enabled`` are not waited for. None = there is nothing to wait for, or it is not known."""
    if window.contacts is None:
        return None
    wanted = [n for n in window.numbers if n and n in enabled]
    if not wanted:
        return None
    return [n for n in wanted if not set(contact_marks(events, n)) - set(window.contacts)]


async def open_window(
    redis: Redis,
    mac: str,
    numbers: Sequence[str | None],
    events: list[dict[str, str]] | None,
    *,
    owner: str | None = None,
) -> Window:
    """``owner``: only this address may fetch the file; otherwise the first one that asks."""
    window = Window(
        numbers=list(numbers),
        opened_at=time.time(),
        contacts=(
            None if events is None else [m for n in numbers if n for m in contact_marks(events, n)]
        ),
    )
    if owner:
        await redis.set(owner_key(mac), owner, ex=WINDOW_SECONDS)
    else:
        await redis.delete(owner_key(mac))
    await redis.set(redis_key(mac), json.dumps(asdict(window)), ex=WINDOW_SECONDS)
    return window


def _parse(raw: str | None) -> Window | None:
    if raw is None:
        return None
    try:
        data: dict[str, Any] = json.loads(raw)
        return Window(**data)
    except (ValueError, TypeError):
        return None


async def get_window(redis: Redis, mac: str) -> tuple[Window, int] | None:
    """The open window and its seconds left, or None when closed."""
    key = redis_key(mac)
    window = _parse(await redis.get(key))
    if window is None:
        return None
    ttl = await redis.ttl(key)
    if ttl is None or ttl <= 0:
        return None
    return window, int(ttl)


async def claim(redis: Redis, mac: str, ip: str, ttl: int) -> bool:
    """The first address that fetches an open file owns it until the window closes (atomic,
    so two first requests at once cannot both get it). True when ``ip`` owns it."""
    if await redis.set(owner_key(mac), ip, nx=True, ex=max(ttl, 1)):
        return True
    return await redis.get(owner_key(mac)) == ip


async def record_fetch(redis: Redis, mac: str, window: Window, ip: str, file_name: str) -> None:
    window.fetched_ip = ip
    window.fetched_at = time.time()
    if file_name not in window.files:
        window.files.append(file_name)
    # KEEPTTL: a fetch does not extend the 15 minutes.
    await redis.set(redis_key(mac), json.dumps(asdict(window)), keepttl=True, xx=True)


async def close_window(redis: Redis, mac: str) -> bool:
    await redis.delete(owner_key(mac))
    return bool(await redis.delete(redis_key(mac)))


async def open_macs(redis: Redis) -> list[str]:
    return [mac_of_key(k) async for k in redis.scan_iter(match=f"{_PREFIX}*", count=100)]

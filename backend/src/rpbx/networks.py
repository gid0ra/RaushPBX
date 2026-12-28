"""Which networks may use the PBX: phone networks and panel management networks.

Two settings, each a list of IPv4 subnets. Phone networks: SIP, voice, phone provisioning and
TFTP. Management networks: the panel. Until an admin saves a list in the panel, both are
RPBX_LAN_CIDR, so an installation that only has that value behaves as before.

A management change must not lock the admin out. It is refused when it leaves out the address the
admin comes from; otherwise it is only tried for CONFIRM_SECONDS and goes back by itself unless
it is confirmed in the panel. The confirmed list stays stored while a change is tried, so a
restart or a crash in between also ends with the old list. Addresses on the server itself
(console, SSH tunnel) are always let in.
"""

import asyncio
import ipaddress
import logging
import secrets
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import phone_config
from rpbx.audit import audit
from rpbx.config import Settings
from rpbx.errors import AppError
from rpbx.models import AppSetting

log = logging.getLogger(__name__)

PHONE_KEY = "network.phone_networks"
MANAGEMENT_KEY = "network.management_networks"
PENDING_KEY = "network.management_pending"
CONFIRM_SECONDS = 60
MAX_NETWORKS = 16
MIN_PREFIX = 8  # 10.0.0.0/8 is the largest private network; anything wider is a typing mistake
_LOCK_ID = 0x72706278_01  # pg_advisory_xact_lock: one change of these settings at a time

Network = ipaddress.IPv4Network
_NEVER = tuple(Network(n) for n in ("0.0.0.0/8", "127.0.0.0/8", "224.0.0.0/3"))


@dataclass(frozen=True)
class Pending:
    """A management list that is being tried and not confirmed yet."""

    id: str
    networks: list[Network]
    until: float  # Unix time

    @property
    def seconds_left(self) -> int:
        return max(0, round(self.until - time.time()))

    @property
    def active(self) -> bool:
        return self.until > time.time()


# ---------------------------------------------------------------------- input
def parse_networks(values: Iterable[str]) -> list[Network]:
    """Validate a list typed by an admin; keeps the order. ``192.168.1.5/24`` means its network."""
    networks: list[Network] = []
    for raw in values:
        value = raw.strip()
        if not value:
            continue
        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError:
            raise AppError(
                422, "network.invalid_subnet", f"Not a subnet such as 192.168.1.0/24: {value[:50]}"
            ) from None
        if not isinstance(network, Network):
            raise AppError(422, "network.ipv6_not_supported", f"IPv4 subnets only: {value[:50]}")
        if network.prefixlen < MIN_PREFIX:
            raise AppError(422, "network.too_wide", f"{network} is wider than /{MIN_PREFIX}")
        if any(network.overlaps(n) for n in _NEVER):
            raise AppError(422, "network.invalid_subnet", f"{network} cannot be used here")
        for other in networks:
            if network.overlaps(other):
                raise AppError(422, "network.overlap", f"{network} overlaps {other}")
        networks.append(network)
    if not networks:
        raise AppError(422, "network.empty", "At least one subnet is needed")
    if len(networks) > MAX_NETWORKS:
        raise AppError(422, "network.too_many", f"At most {MAX_NETWORKS} subnets")
    return networks


def is_local(address: str) -> bool:
    """The server itself: console, SSH tunnel to 127.0.0.1, or no IP connection at all."""
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return True


def contains(networks: Iterable[Network], address: str | None) -> bool:
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return False
    return any(ip in n for n in networks)


# ---------------------------------------------------------------------- stored values
def _from_env(lan_cidr: str) -> list[Network]:
    """RPBX_LAN_CIDR as it is: an existing value is never refused here."""
    try:
        return [Network(lan_cidr.strip(), strict=False)] if lan_cidr.strip() else []
    except ValueError:
        log.error("RPBX_LAN_CIDR is not an IPv4 network: %s", lan_cidr)
        return []


def _stored(value: Any) -> list[Network]:
    try:
        return [Network(n) for n in value] if isinstance(value, list) else []
    except (ValueError, TypeError):
        return []


def joined(stored: Any, lan_cidr: str) -> list[str]:
    """A stored list together with the default of this device."""
    both = ipaddress.collapse_addresses(_stored(stored) + _from_env(lan_cidr))
    return [str(n) for n in both]


async def _value(db: AsyncSession, key: str) -> Any:
    return await db.scalar(select(AppSetting.value).where(AppSetting.key == key))


async def phone_networks(db: AsyncSession, settings: Settings) -> list[Network]:
    return _stored(await _value(db, PHONE_KEY)) or _from_env(settings.lan_cidr)


async def confirmed_management_networks(db: AsyncSession, settings: Settings) -> list[Network]:
    return _stored(await _value(db, MANAGEMENT_KEY)) or _from_env(settings.lan_cidr)


async def stored_pending(db: AsyncSession) -> Pending | None:
    """The change being tried, also when its time is over (see ``Pending.active``)."""
    value = await _value(db, PENDING_KEY)
    if not isinstance(value, dict):
        return None
    networks = _stored(value.get("networks"))
    until = value.get("until")
    if not networks or not isinstance(until, int | float):
        return None
    return Pending(str(value.get("id")), networks, float(until))


async def management_networks(db: AsyncSession, settings: Settings) -> list[Network]:
    """The list in force now: the one being tried, else the confirmed one."""
    pending = await stored_pending(db)
    if pending is not None and pending.active:
        return pending.networks
    return await confirmed_management_networks(db, settings)


async def pbx_address(db: AsyncSession, settings: Settings) -> str | None:
    """The PBX's own address that phones are given (RPBX_PBX_ADDRESS when set)."""
    return phone_config.lan_address(await phone_networks(db, settings), settings.pbx_address)


# ---------------------------------------------------------------------- changes
async def lock(db: AsyncSession) -> None:
    """Serialize changes; held until the caller's transaction ends."""
    await db.execute(select(func.pg_advisory_xact_lock(_LOCK_ID)))


async def store(db: AsyncSession, key: str, value: Any) -> None:
    """Write (or with None delete) one setting; the caller commits."""
    row = await db.get(AppSetting, key)
    if value is None:
        if row is not None:
            await db.delete(row)
    elif row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def as_strings(networks: Iterable[Network]) -> list[str]:
    return [str(n) for n in networks]


async def start_trial(db: AsyncSession, networks: list[Network]) -> Pending:
    pending = Pending(secrets.token_hex(8), networks, time.time() + CONFIRM_SECONDS)
    await store(
        db,
        PENDING_KEY,
        {"id": pending.id, "networks": as_strings(networks), "until": pending.until},
    )
    return pending


async def drop_expired(db: AsyncSession) -> bool:
    """Remove a change whose time is over and note it in the audit log."""
    await lock(db)
    pending = await stored_pending(db)
    if pending is None or pending.active:
        return False
    await store(db, PENDING_KEY, None)
    audit(
        db,
        "settings.management_networks_reverted",
        actor="system",
        target="network",
        details={"networks": as_strings(pending.networks), "reason": "not_confirmed"},
    )
    await db.commit()
    log.warning("management networks: the change was not confirmed and went back")
    return True


async def expiry_loop(
    sessionmaker: async_sessionmaker[AsyncSession], interval: float = 10.0
) -> None:
    """Tidy up unconfirmed changes (runs in the API). They stop counting at their time anyway."""
    while True:
        await asyncio.sleep(interval)
        try:
            async with sessionmaker() as db:
                if await _value(db, PENDING_KEY) is not None:
                    await drop_expired(db)
        except (SQLAlchemyError, OSError) as exc:
            log.warning("management networks: check failed (%s), trying again", exc)


class PhoneNetworks:
    """The phone networks for servers that answer packets (rpbx-prov): read from the database
    now and then, checked without waiting. Lets nobody in before the first ``refresh``."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self.sessionmaker = sessionmaker
        self.settings = settings
        self.networks: list[Network] = []

    async def refresh(self) -> None:
        async with self.sessionmaker() as db:
            self.networks = await phone_networks(db, self.settings)

    def allows(self, address: str | None) -> bool:
        return contains(self.networks, address)

    async def watch(self, interval: float = 5.0) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.refresh()
            except (SQLAlchemyError, OSError) as exc:
                log.warning("phone networks not read (%s), keeping the last ones", exc)

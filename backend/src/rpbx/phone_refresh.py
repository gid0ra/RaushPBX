"""After a change: does a desk phone still have its old settings, and how does it get the new ones?

- **Fingerprint:** at each fetch of its file RaushPBX stores a keyed fingerprint of the account
  settings in it (extension, name, password, voicemail, PBX address) and compares it with what it
  would send now. Different = the phone still has its old settings. No password is stored for this.
- **"Send settings to the phone":** a SIP NOTIFY (check-sync) to the phone's own registration, only
  for brands whose maker describes what the phone then does (``can_notify``), and never while an
  extension of the phone has a call. Sent is not success: only the fetch is.
- **The old extension:** Asterisk keeps the registration of the extension a phone had before until
  it expires (up to an hour), so calls to it would still ring this phone. When the phone has
  fetched its new file, that registration is ended, never earlier: the NOTIFY goes there.
"""

import json
import logging
import re
import secrets
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Literal

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import networks, phone_config, tftp_window
from rpbx.asterisk.ami import AmiClient, AmiError
from rpbx.asterisk.apply import WANTED_KEY
from rpbx.audit import audit
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.models import Extension, Phone
from rpbx.phones import off_accounts
from rpbx.status import contact_from_ami

log = logging.getLogger(__name__)

SettingsState = Literal["never", "unknown", "current", "old"]
SendState = Literal[
    "ready",
    "unsupported",
    "no_extension",
    "not_registered",
    "other_address",
    "in_call",
    "no_asterisk",
]
SendResult = Literal["waiting", "fetched", "not_fetched"]


# ------------------------------------------------------------------ fingerprint
def mark(
    box: SecretBox, server: str, accounts: Iterable[phone_config.Account], off: Iterable[int]
) -> str:
    """Of everything about the accounts in a phone's file, switched off ones too."""
    listed: list[list] = [
        [a.number, a.display_name, a.password, a.voicemail]
        + ([a.position] if a.position > 1 else [])
        for a in accounts
    ]
    listed += [["off", position] for position in off]
    return box.fingerprint(json.dumps([server, phone_config.SIP_PORT, listed]))


def given_accounts(phone: Phone) -> list[int]:
    """Positions of the accounts the phone has or ever had from RaushPBX."""
    return sorted({*(phone.prov_given_accounts or []), *(a.position for a in phone.accounts)})


async def marks_now(
    db: AsyncSession, settings: Settings, box: SecretBox, phones: list[Phone]
) -> dict[str, str | None]:
    """By MAC: the fingerprint of what each phone would get now; None = no extension. Empty when
    the PBX address is not known."""
    server = await networks.pbx_address(db, settings)
    if server is None:
        return {}
    numbers = {n for p in phones for n in p.numbers}
    rows = await db.scalars(select(Extension).where(Extension.number.in_(numbers)))
    found = {e.number: (e, box.decrypt(e.secret_enc)) for e in rows}
    now: dict[str, str | None] = {}
    for phone in phones:
        accounts = [
            phone_config.Account(i, n, found[n][0].display_name, found[n][1], found[n][0].voicemail)
            for i, n in enumerate(phone.by_position, start=1)
            if n and n in found
        ]
        now[phone.mac] = mark(box, server, accounts, off_accounts(phone)) if accounts else None
    return now


def settings_state(box: SecretBox, phone: Phone, now: dict[str, str | None]) -> SettingsState:
    if phone.prov_fetched_mark is None and phone.prov_fetched_at is None:
        return "never"
    if phone.mac not in now or not box.own_fingerprint(phone.prov_fetched_mark):
        return "unknown"
    return "current" if phone.prov_fetched_mark == now[phone.mac] else "old"


def old_extensions(phone: Phone) -> list[str]:
    """Extensions in the phone's file that are not its own any more."""
    return [n for n in phone.prov_fetched_extensions or [] if n not in phone.numbers]


async def remember_known(sessionmaker, settings: Settings, box: SecretBox) -> None:
    """Phones that fetched their file before RaushPBX kept fingerprints (or with the key of another
    installation, after a restore): what they would get now counts as what they have. So no phone
    gets a false warning after the update, and the next change shows."""
    async with sessionmaker() as db:
        rows = await db.scalars(
            select(Phone).where(Phone.prov_fetched_at.is_not(None)).with_for_update()
        )
        unknown = [p for p in rows if not box.own_fingerprint(p.prov_fetched_mark)]
        if not unknown:
            return
        now = await marks_now(db, settings, box, unknown)
        for phone in unknown:
            if now.get(phone.mac):
                phone.prov_fetched_mark = now[phone.mac]
                phone.prov_fetched_extensions = phone.numbers
                phone.prov_given_accounts = given_accounts(phone)
        await db.commit()


async def remember_known_once(sessionmaker, settings: Settings, box: SecretBox) -> None:
    """When the API starts; a failure is only logged, and tried again at the next start."""
    try:
        await remember_known(sessionmaker, settings, box)
    except Exception:
        log.exception("phones: what they fetched before was not noted")


# --------------------------------------------------- the phone's registrations
_MAC = re.compile(r"(?<![0-9A-Fa-f])((?:[0-9A-Fa-f]{2}[:-]?){5}[0-9A-Fa-f]{2})(?![0-9A-Fa-f])")
# What each brand calls itself when it registers (User-Agent).
_BRAND = {
    "yealink": ("yealink",),
    "grandstream": ("grandstream",),
    "cisco-mpp": ("cisco",),
    "cisco-79xx": ("cisco", "csco"),
}


def user_agent_macs(user_agent: str) -> set[str]:
    """MAC addresses in a User-Agent (Yealink, Grandstream and Cisco send theirs)."""
    return {re.sub(r"[:-]", "", m).lower() for m in _MAC.findall(user_agent or "")}


def contact_ip(event: dict[str, str]) -> str | None:
    return contact_from_ami(event)["ip"]


def is_phone(event: dict[str, str], mac: str, vendor: str, ips: Iterable[str | None]) -> bool:
    """Whether a registration is this phone's and not another device's of the same extension: by the
    MAC address it names, otherwise by the address its file was fetched from and its brand."""
    agent = event.get("UserAgent", "")
    if macs := user_agent_macs(agent):
        return mac in macs
    brand = _BRAND.get(vendor, ("",))
    ip = contact_ip(event)
    return ip is not None and ip in set(ips) and any(b in agent.lower() for b in brand)


def phone_contacts(
    events: list[dict[str, str]],
    numbers: Iterable[str],
    mac: str,
    vendor: str,
    ips: Iterable[str | None],
) -> list[dict[str, str]]:
    wanted, ips = set(numbers), list(ips)
    return [
        e for e in events if contact_from_ami(e)["aor"] in wanted and is_phone(e, mac, vendor, ips)
    ]


# ------------------------------------------------------------ "send settings"
# How long a phone may take after the NOTIFY. A Cisco waits until it has been idle for 20 seconds,
# restarts and then fetches its files.
FETCH_SECONDS = 300
_SEND_KEPT_SECONDS = 3600


def can_notify(vendor: str, model: str) -> bool:
    """Only phones whose maker says what they do with a NOTIFY check-sync:

    - Cisco 7940/7960: "Cisco SIP IP Administrator Guide, Version 7.5", remote reboot: when idle for
      20 seconds the phone fetches syncinfo.xml and restarts if the sync value in it is not its own.
    - Grandstream GXP16xx: not yet. Its guide only says that the phone asks for a password (401),
      not for which one, nor what it does then.
    """
    return vendor == "cisco-79xx" and phone_config.is_cisco_7940(model)


def _send_key(mac: str) -> str:
    return f"rpbx:phone:send:{mac}"


def _sync_key(ip: str) -> str:
    return f"rpbx:phone:sync:{ip}"


async def sync_file(redis: Redis, ip: str) -> bytes | None:
    """syncinfo.xml for a Cisco 7940/7960 that was asked to fetch its settings: a value no phone has
    yet, for any firmware ("*"). Otherwise there is no such file and the phone goes on."""
    value = await redis.get(_sync_key(ip))
    return f'<IMAGE VERSION="*" SYNC="{value}"/>\n'.encode() if value else None


def _busy(channels: list[dict[str, str]], numbers: Iterable[str]) -> bool:
    prefixes = tuple(f"PJSIP/{n}-" for n in numbers)
    return any(c.get("Channel", "").startswith(prefixes) for c in channels)


@dataclass
class Live:
    """What Asterisk says about one phone now."""

    send: SendState
    target: dict[str, str] | None = None  # the registration a NOTIFY goes to
    registered: list[str] = field(default_factory=list)  # its extensions, old ones too


async def look(ami: AmiClient | None, phone: Phone) -> Live:
    had = phone.prov_fetched_extensions or []
    numbers = list(dict.fromkeys([*had, *phone.numbers]))
    if ami is None:
        return Live("no_asterisk")
    try:
        events = await ami.pjsip_contacts()
        own = phone_contacts(events, numbers, phone.mac, phone.vendor, [phone.prov_fetched_ip])
        registered = [n for n in numbers if any(contact_from_ami(e)["aor"] == n for e in own)]
        if not can_notify(phone.vendor, phone.model):
            return Live("unsupported", registered=registered)
        if not phone.numbers:
            return Live("no_extension", registered=registered)
        if not own:
            return Live("not_registered")
        # Its file holds a password: a device that only calls itself this phone must not get it.
        known = [e for e in own if contact_ip(e) == phone.prov_fetched_ip]
        if not known:
            return Live("other_address", registered=registered)
        if _busy(await ami.channels(), numbers):
            return Live("in_call", registered=registered)
    except AmiError as exc:
        log.warning("phone %s: Asterisk could not be asked: %s", phone.mac, exc)
        return Live("no_asterisk")
    return Live("ready", target=known[0], registered=registered)


_REFUSED: dict[str, tuple[int, str]] = {
    "unsupported": (409, "This phone cannot be told to fetch its settings"),
    "no_extension": (409, "This phone has no extension"),
    "not_registered": (409, "This phone is not registered"),
    "other_address": (409, "This phone has another address than at its last fetch"),
    "in_call": (409, "This phone is in a call"),
    "no_asterisk": (503, "Asterisk does not answer"),
}


async def send(redis: Redis, ami: AmiClient | None, phone: Phone) -> str:
    """Tell the phone to fetch its settings; returns the address it was sent to."""
    live = await look(ami, phone)
    if live.target is None or ami is None:
        status, message = _REFUSED[live.send]
        raise AppError(status, f"phone.send_{live.send}", message)
    ip = contact_ip(live.target) or ""
    try:
        events = await ami.pjsip_contacts()
        # The phone may fetch its own file before it is asked to.
        await tftp_window.open_window(redis, phone.mac, phone.by_position, events, owner=ip)
        await redis.set(_sync_key(ip), secrets.token_hex(8), ex=tftp_window.WINDOW_SECONDS)
        await ami.notify(live.target["Uri"], "check-sync")
    except AmiError as exc:
        await tftp_window.close_window(redis, phone.mac)
        await redis.delete(_sync_key(ip))
        raise AppError(503, "phone.send_no_asterisk", "Asterisk does not answer") from exc
    await redis.set(_send_key(phone.mac), str(time.time()), ex=_SEND_KEPT_SECONDS)
    return ip


async def sent(redis: Redis, phone: Phone) -> tuple[datetime | None, SendResult | None]:
    """When the phone was last told, and what came of it: decided by the fetch alone."""
    raw = await redis.get(_send_key(phone.mac))
    if raw is None:
        return None, None
    at = datetime.fromtimestamp(float(raw), UTC)
    if phone.prov_fetched_at is not None and phone.prov_fetched_at > at:
        return at, "fetched"
    late = (datetime.now(UTC) - at).total_seconds() > FETCH_SECONDS
    return at, "not_fetched" if late else "waiting"


async def forget_sent(redis: Redis, mac: str) -> None:
    await redis.delete(_send_key(mac))


# --------------------------------------------- a fetch, and the old extension
_MOVED_PREFIX = "rpbx:phone:moved:"
_MOVED_SECONDS = 1800


@dataclass
class Moved:
    """A phone that fetched a file without an extension it had before."""

    vendor: str
    old: list[str]
    new: list[str]
    ip: str
    ip_before: str | None
    # Set when the old registrations were ended the first time.
    marks: list[str] | None = None  # registrations of the new extensions then
    left: list[list[str]] = field(default_factory=list)  # old ones at ip_before: [name, call id]


async def fetched(
    redis: Redis, box: SecretBox, phone: Phone, ip: str, values: phone_config.PhoneSettings
) -> None:
    """Note on the phone (not committed) what it has just fetched."""
    now = [a.number for a in values.accounts]
    old = [n for n in phone.prov_fetched_extensions or [] if n not in now]
    if old:
        moved = Moved(phone.vendor, old, now, ip, phone.prov_fetched_ip)
        key = _MOVED_PREFIX + phone.mac
        await redis.set(key, json.dumps(asdict(moved)), ex=_MOVED_SECONDS)
    phone.prov_fetched_at = datetime.now(UTC)
    phone.prov_fetched_ip = ip
    phone.prov_fetched_mark = mark(box, values.server, values.accounts, values.off)
    phone.prov_fetched_extensions = now
    phone.prov_given_accounts = given_accounts(phone)
    await redis.delete(_sync_key(ip))


def _new_marks(events: list[dict[str, str]], moved: Moved) -> set[str]:
    """Registrations of the extensions it has now. An extension it kept renews its registration all
    the time; with another Call-ID the phone has restarted."""
    return {
        f"{e.get('ObjectName')} {e.get('CallId', '')}"
        for e in events
        if contact_from_ami(e)["aor"] in moved.new
    }


async def end_old_registrations(redis: Redis, ami: AmiClient | None, sessionmaker) -> list[str]:
    """Ends the registrations of extensions that phones had before. Once right after the fetch, and
    once more when the phone registers anew: until it has restarted it may have
    registered with the old one again. Returns the numbers it ended."""
    keys = [k async for k in redis.scan_iter(match=f"{_MOVED_PREFIX}*", count=100)]
    if not keys or ami is None:
        return []
    try:
        events = await ami.pjsip_contacts()
    except AmiError as exc:
        log.warning("old registrations: contacts not read: %s", exc)
        return []
    done: list[str] = []
    for key in keys:
        raw = await redis.get(key)
        if raw is None:
            continue
        mac, moved = key[len(_MOVED_PREFIX) :], Moved(**json.loads(raw))
        first = moved.marks is None
        if not first and not _new_marks(events, moved) - set(moved.marks or []):
            continue  # has not registered with its new extension yet
        gone = phone_contacts(events, moved.old, mac, moved.vendor, [moved.ip])
        before = phone_contacts(events, moved.old, mac, moved.vendor, [moved.ip_before])
        names = {e["ObjectName"] for e in gone}
        if first and phone_contacts(events, moved.new, mac, moved.vendor, [moved.ip]):
            gone += [e for e in before if e["ObjectName"] not in names]  # has restarted already
        elif first:
            # It may have another address since its restart. What is registered from the address
            # before is left alone until the phone is seen with its new extension.
            moved.left = [
                [e["ObjectName"], e.get("CallId", "")]
                for e in before
                if e["ObjectName"] not in names
            ]
        else:
            gone += [e for e in before if [e["ObjectName"], e.get("CallId", "")] in moved.left]
        ended = []
        try:
            for event in gone:
                number = contact_from_ami(event)["aor"]
                if await ami.expire_contact(event["ObjectName"], number):
                    ended.append(number)
        except AmiError as exc:
            log.warning("phone %s: an old registration was not ended: %s", mac, exc)
            continue  # again at the next look
        if first and moved.vendor == "cisco-79xx":
            await redis.set(WANTED_KEY, "1")  # the old extension kept this phone's SIP settings
        if first and moved.new:
            moved.marks = sorted(_new_marks(events, moved))
            await redis.set(key, json.dumps(asdict(moved)), keepttl=True, xx=True)
        else:
            await redis.delete(key)
        if ended:
            done += ended
            async with sessionmaker() as db:
                audit(
                    db,
                    "phone.old_extension_ended",
                    actor="provisioning",
                    target=mac,
                    details={"extensions": sorted(set(ended))},
                )
                await db.commit()
    return done

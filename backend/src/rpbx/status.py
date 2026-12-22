"""Live Asterisk status (ARI) and PJSIP contacts (AMI), cached briefly in Redis."""

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from redis.asyncio import Redis

log = logging.getLogger(__name__)

ASTERISK_KEY = "rpbx:status:asterisk"
CONTACTS_KEY = "rpbx:status:contacts"
REGISTRATIONS_KEY = "rpbx:status:registrations"

AsteriskState = Literal["up", "down", "unconfigured"]

# sip:1001@172.30.20.101:5060;ob or sip:127.0.0.1:5090 (trunk)  ->  host, port
_URI_HOST = re.compile(r"sips?:(?:[^@;>]*@)?\[?([0-9A-Za-z.:-]+?)\]?(?::(\d+))?(?:[;>?]|$)")


class AsteriskInfoSource(Protocol):
    async def info(self) -> dict: ...


class ContactSource(Protocol):
    async def pjsip_contacts(self) -> list[dict[str, str]]: ...


class RegistrationSource(Protocol):
    async def pjsip_registrations(self) -> list[dict[str, str]]: ...


def _parse_time(value: str | None) -> str | None:
    if not value:
        return None
    try:  # Asterisk: 2026-12-22T06:13:33.291+0000
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%f%z").isoformat()
    except ValueError:
        return None


def contact_from_ami(event: dict[str, str]) -> dict[str, Any]:
    """Keep only what the dashboard needs (never Call-ID, path or auth details)."""
    # Dynamic contacts are "<aor>;@<hash>", static ones (trunks) "<aor>@@<hash>".
    aor = event.get("Aor") or event.get("ObjectName", "").split(";@", 1)[0].split("@@", 1)[0]
    match = _URI_HOST.search(event.get("Uri", ""))
    rtt = event.get("RoundtripUsec", "")
    expires = event.get("ExpirationTime", "")
    return {
        "aor": aor,
        "ip": match.group(1) if match else (event.get("ViaAddr") or None),
        "port": int(match.group(2)) if match and match.group(2) else None,
        "user_agent": event.get("UserAgent") or None,
        "status": event.get("Status") or "Unknown",
        "rtt_ms": round(int(rtt) / 1000, 1) if rtt.isdigit() and int(rtt) > 0 else None,
        "expires_at": (
            datetime.fromtimestamp(int(expires), UTC).isoformat() if expires.isdigit() else None
        ),
    }


async def _cached(redis: Redis, key: str, ttl: float, produce) -> Any:
    try:
        raw = await redis.get(key)
        if raw is not None:
            return json.loads(raw)
    except Exception:  # cache is optional: fall through to a live query
        log.warning("status cache read failed", exc_info=True)
    value = await produce()
    try:
        await redis.set(key, json.dumps(value), px=int(ttl * 1000))
    except Exception:
        log.warning("status cache write failed", exc_info=True)
    return value


async def asterisk_status(
    redis: Redis, source: AsteriskInfoSource | None, ttl: float
) -> dict[str, Any]:
    async def produce() -> dict[str, Any]:
        if source is None:
            return {"state": "unconfigured", "error": "asterisk.not_configured"}
        try:
            info = await source.info()
        except Exception as exc:
            log.warning("asterisk status: %s", exc)
            return {"state": "down", "error": "asterisk.unreachable"}
        status = info.get("status", {})
        return {
            "state": "up",
            "error": None,
            "version": info.get("system", {}).get("version"),
            "started_at": _parse_time(status.get("startup_time")),
            "last_reload_at": _parse_time(status.get("last_reload_time")),
        }

    result = dict(await _cached(redis, ASTERISK_KEY, ttl, produce))
    started = result.get("started_at")
    result["uptime_seconds"] = (
        int((datetime.now(UTC) - datetime.fromisoformat(started)).total_seconds())
        if started
        else None
    )
    return result


async def contacts_status(redis: Redis, source: ContactSource | None, ttl: float) -> dict[str, Any]:
    """{"state": ..., "error": ..., "contacts": [...]}"""

    async def produce() -> dict[str, Any]:
        if source is None:
            return {"state": "unconfigured", "error": "asterisk.not_configured", "contacts": []}
        try:
            events = await source.pjsip_contacts()
        except Exception as exc:
            log.warning("contact status: %s", exc)
            return {"state": "down", "error": "asterisk.unreachable", "contacts": []}
        return {"state": "up", "error": None, "contacts": [contact_from_ami(e) for e in events]}

    return await _cached(redis, CONTACTS_KEY, ttl, produce)


ExtensionState = Literal["online", "unreachable", "offline", "disabled", "unknown"]


def extension_state(enabled: bool, contacts: list[dict], asterisk_up: bool) -> ExtensionState:
    if not enabled:
        return "disabled"
    if not asterisk_up:
        return "unknown"
    if not contacts:
        return "offline"
    if any(c["status"] in ("Reachable", "NonQualified", "Unknown") for c in contacts):
        return "online"
    return "unreachable"


async def registrations_status(
    redis: Redis, source: RegistrationSource | None, ttl: float
) -> dict[str, Any]:
    """{"state": ..., "error": ..., "registrations": {object name: status}}"""

    async def produce() -> dict[str, Any]:
        if source is None:
            return {
                "state": "unconfigured",
                "error": "asterisk.not_configured",
                "registrations": {},
            }
        try:
            events = await source.pjsip_registrations()
        except Exception as exc:
            log.warning("registration status: %s", exc)
            return {"state": "down", "error": "asterisk.unreachable", "registrations": {}}
        return {
            "state": "up",
            "error": None,
            "registrations": {
                e.get("ObjectName", ""): e.get("Status") or "Unknown" for e in events
            },
        }

    return await _cached(redis, REGISTRATIONS_KEY, ttl, produce)


TrunkState = Literal[
    "registered", "rejected", "not_registered", "reachable", "unreachable", "unknown", "disabled"
]


def trunk_state(
    enabled: bool,
    type_: str,
    registration: str | None,
    contacts: list[dict],
    asterisk_up: bool,
) -> TrunkState:
    """Registration trunks report the provider's answer to REGISTER; IP trunks the result of
    the OPTIONS check (qualify) to the provider."""
    if not enabled:
        return "disabled"
    if not asterisk_up:
        return "unknown"
    if type_ == "registration":
        if registration == "Registered":
            return "registered"
        if registration == "Rejected":
            return "rejected"
        return "not_registered"
    statuses = {c["status"] for c in contacts}
    if "Reachable" in statuses:
        return "reachable"
    if "Unreachable" in statuses:
        return "unreachable"
    return "unknown"

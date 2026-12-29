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
QUEUES_KEY = "rpbx:status:queues"

AsteriskState = Literal["up", "down", "unconfigured"]

# sip:1001@192.168.1.101:5060;ob or sip:127.0.0.1:5090 (trunk)  ->  host, port
_URI_HOST = re.compile(r"sips?:(?:[^@;>]*@)?\[?([0-9A-Za-z.:-]+?)\]?(?::(\d+))?(?:[;>?]|$)")


class AsteriskInfoSource(Protocol):
    async def info(self) -> dict: ...


class ContactSource(Protocol):
    async def pjsip_contacts(self) -> list[dict[str, str]]: ...


class RegistrationSource(Protocol):
    async def pjsip_registrations(self) -> list[dict[str, str]]: ...


class QueueSource(Protocol):
    async def queue_status(self) -> list[dict[str, str]]: ...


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


async def cached(redis: Redis, key: str, ttl: float, produce) -> Any:
    """The value of ``key``, or what ``produce`` returns, kept for ``ttl`` seconds."""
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

    result = dict(await cached(redis, ASTERISK_KEY, ttl, produce))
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

    return await cached(redis, CONTACTS_KEY, ttl, produce)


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

    return await cached(redis, REGISTRATIONS_KEY, ttl, produce)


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


def _int(value: str | None) -> int:
    try:
        return int(value or 0)
    except ValueError:
        return 0


def parse_queues(events: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """AMI QueueStatus events -> {queue name: {calls, holdtime, talktime, completed, abandoned,
    members: [...], callers: [...]}}; members and callers in the order Asterisk sends them."""
    queues: dict[str, dict[str, Any]] = {}

    def queue(name: str) -> dict[str, Any]:
        return queues.setdefault(
            name,
            {"calls": 0, "holdtime": 0, "talktime": 0, "completed": 0, "abandoned": 0,
             "members": [], "callers": []},
        )  # fmt: skip

    for e in events:
        name = e.get("Queue", "")
        if not name:
            continue
        kind = e.get("Event")
        if kind == "QueueParams":
            queue(name).update(
                calls=_int(e.get("Calls")),
                holdtime=_int(e.get("Holdtime")),
                talktime=_int(e.get("TalkTime")),
                completed=_int(e.get("Completed")),
                abandoned=_int(e.get("Abandoned")),
            )
        elif kind == "QueueMember":
            queue(name)["members"].append(
                {
                    "name": e.get("Name", ""),
                    "status": _int(e.get("Status")),
                    "paused": e.get("Paused") == "1",
                    "in_call": e.get("InCall") == "1",
                    "calls_taken": _int(e.get("CallsTaken")),
                    "last_call": _int(e.get("LastCall")),
                }
            )
        elif kind == "QueueEntry":
            queue(name)["callers"].append(
                {
                    "position": _int(e.get("Position")),
                    "caller_id": e.get("CallerIDNum") or None,
                    "wait": _int(e.get("Wait")),
                }
            )
    return queues


async def queues_status(redis: Redis, source: QueueSource | None, ttl: float) -> dict[str, Any]:
    """{"state": ..., "error": ..., "queues": parse_queues(...)}"""

    async def produce() -> dict[str, Any]:
        if source is None:
            return {"state": "unconfigured", "error": "asterisk.not_configured", "queues": {}}
        try:
            events = await source.queue_status()
        except Exception as exc:
            log.warning("queue status: %s", exc)
            return {"state": "down", "error": "asterisk.unreachable", "queues": {}}
        return {"state": "up", "error": None, "queues": parse_queues(events)}

    return await cached(redis, QUEUES_KEY, ttl, produce)


MemberState = Literal["available", "ringing", "in_call", "paused", "unavailable", "unknown"]

# Asterisk device states (AST_DEVICE_*) as QueueMember reports them.
_RINGING = {6, 7}  # ringing, ring in use
_IN_CALL = {2, 3, 8}  # in use, busy, on hold


def member_state(member: dict[str, Any] | None, asterisk_up: bool) -> MemberState:
    if not asterisk_up or member is None:
        return "unknown"
    if member["paused"]:
        return "paused"
    status = member["status"]
    if status in _RINGING:
        return "ringing"
    if status in _IN_CALL or member["in_call"]:
        return "in_call"
    if status == 1:
        return "available"
    return "unavailable"

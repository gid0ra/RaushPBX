"""Calls in progress, from the channels Asterisk lists over AMI (CoreShowChannels).

A call has one channel per side; they share ``Linkedid``. The caller's channel says where the call
is: the generated contexts are named after the queue, ring group or menu, and its application is
Queue, Dial or VoiceMail.
"""

import logging
import re
from typing import Any, Protocol

from redis.asyncio import Redis

from rpbx.asterisk.render import TRUNK_PREFIX
from rpbx.status import cached

log = logging.getLogger(__name__)

LIVE_CALLS_KEY = "rpbx:status:live-calls"

_ENDPOINT = re.compile(r"^PJSIP/(.+)-[0-9a-f]{8,}$")
_PLACE = re.compile(r"^rpbx-(queue|group|ivr)-(\d+)$")
_OUTSIDE = re.compile(r"^PJSIP/([0-9*#+]+)@")
# Where the number dialled is still the extension of the channel.
_DIALLED = ("internal", "rpbx-voicemail", "rpbx-busy", "rpbx-no-answer", "rpbx-offline")
_CALLED_APPS = ("AppDial", "AppDial2", "AppQueue")


class ChannelSource(Protocol):
    async def channels(self) -> list[dict[str, str]]: ...


def _endpoint(channel: dict[str, str]) -> str:
    match = _ENDPOINT.match(channel.get("Channel", ""))
    return match.group(1) if match else ""


def _seconds(value: str) -> int:
    """Duration as Asterisk writes it: hours:minutes:seconds (hours may pass 24)."""
    parts = value.split(":")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return 0
    hours, minutes, seconds = (int(p) for p in parts)
    return hours * 3600 + minutes * 60 + seconds


def _is_trunk(endpoint: str) -> bool:
    return endpoint.startswith(TRUNK_PREFIX)


def _state(caller: dict[str, str], talking: bool, place: str) -> str:
    app = caller.get("Application", "")
    if talking:
        return "talking"
    if app == "Queue":
        return "waiting"
    if app == "VoiceMail":
        return "voicemail"
    if app == "Dial":
        return "ringing"
    return "menu" if place == "ivr" else "other"


def parse_calls(events: list[dict[str, str]]) -> list[dict[str, Any]]:
    """One entry per call, the longest first."""
    by_call: dict[str, list[dict[str, str]]] = {}
    for e in events:
        if _endpoint(e):  # only phones and trunks; not Asterisk's own helper channels
            by_call.setdefault(e.get("Linkedid") or e.get("Uniqueid", ""), []).append(e)

    calls = []
    for key, channels in by_call.items():
        # The first channel of the call; after a transfer it may be gone.
        caller = min(
            channels,
            key=lambda c: (
                c.get("Uniqueid") != key,
                c.get("Application") in _CALLED_APPS,
                -_seconds(c.get("Duration", "")),
            ),
        )
        others = [c for c in channels if c is not caller]
        bridge = caller.get("BridgeId", "")
        partner = next((c for c in others if bridge and c.get("BridgeId") == bridge), None)
        source = _endpoint(caller)
        called = [_endpoint(c) for c in others]
        outside = _OUTSIDE.match(caller.get("ApplicationData", ""))
        trunk = next((e for e in (source, *called) if _is_trunk(e)), "")
        direction = "inbound" if _is_trunk(source) else "outbound" if trunk else "internal"
        place = _PLACE.match(caller.get("Context", ""))
        number = caller.get("CallerIDNum", "")
        if outside and direction == "outbound":
            to = outside.group(1)
        elif partner:
            to = "" if _is_trunk(_endpoint(partner)) else _endpoint(partner)
        elif not others and caller.get("Context") in _DIALLED:
            to = caller.get("Exten", "")
        else:
            to = ""
        calls.append(
            {
                "id": key,
                "direction": direction,
                "state": _state(caller, partner is not None, place.group(1) if place else ""),
                # The caller ID of an outgoing call may already be the one for the provider.
                "from_number": (
                    ("" if number == "<unknown>" else number) if _is_trunk(source) else source
                ),
                "to_number": to,
                "ringing": sorted(
                    {e for e in called if not _is_trunk(e)} if partner is None else set()
                ),
                "trunk": trunk.removeprefix(TRUNK_PREFIX),
                "place": place.group(1) if place else None,
                "place_number": place.group(2) if place else None,
                "seconds": max(_seconds(c.get("Duration", "")) for c in channels),
            }
        )
    return sorted(calls, key=lambda c: -c["seconds"])


async def live_calls(redis: Redis, source: ChannelSource | None, ttl: float) -> dict[str, Any]:
    """{"state": ..., "error": ..., "calls": parse_calls(...)}"""

    async def produce() -> dict[str, Any]:
        if source is None:
            return {"state": "unconfigured", "error": "asterisk.not_configured", "calls": []}
        try:
            events = await source.channels()
        except Exception as exc:
            log.warning("calls in progress: %s", exc)
            return {"state": "down", "error": "asterisk.unreachable", "calls": []}
        return {"state": "up", "error": None, "calls": parse_calls(events)}

    return await cached(redis, LIVE_CALLS_KEY, ttl, produce)

"""Which refused requests of phones are reported (rpbx-prov: HTTP and TFTP). Anybody on the
network can send requests, so the log and the audit log must not grow with them."""

import logging
import re
import time

log = logging.getLogger(__name__)

REPEAT_SECONDS = 60  # the same refusal is reported once in this time
PER_MINUTE = 30  # and all refusals of one server together at most this often
MAX_PATH = 120

# The part of a link that is secret, also when it is cut off or stands in the wrong place.
_LINK = re.compile(r"(?<![^/])([ps])(/+)[^/]+")
_LONG = re.compile(r"[A-Za-z0-9_-]{20,}")


def hidden_path(path: str) -> str:
    """The path of a request without the token of a link."""
    path = _LINK.sub(r"\1\2<token>", path)
    return _LONG.sub("<token>", path)[:MAX_PATH].replace("\0", "")


class RefusalLimit:
    """In memory; the number of remembered refusals is bounded by the limit per minute."""

    def __init__(self, server: str) -> None:
        self.server = server
        self._seen: dict[tuple[str, str, str], float] = {}
        self._times: list[float] = []
        self._dropped = False

    def allows(self, name: str, ip: str, reason: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        self._seen = {k: t for k, t in self._seen.items() if now - t < REPEAT_SECONDS}
        self._times = [t for t in self._times if now - t < 60]
        if (name, ip, reason) in self._seen:
            return False
        if len(self._times) >= PER_MINUTE:
            if not self._dropped:
                log.warning("%s: too many refused requests, not all are logged", self.server)
            self._dropped = True
            return False
        self._dropped = False
        self._seen[(name, ip, reason)] = now
        self._times.append(now)
        return True

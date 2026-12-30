"""Which refused requests of phones are reported (rpbx-prov: HTTP and TFTP). Anybody on the
network can send requests, so the log and the audit log must not grow with them."""

import logging
import re
import time

log = logging.getLogger(__name__)

REPEAT_SECONDS = 60  # the same refusal is reported once in this time
PER_MINUTE = 30  # and all refusals of one kind together at most this often
PER_ADDRESS = 12  # so that one address cannot use up what is reported about the others
# Refusals about a link, a phone or an extension. Every other reason is noise that anybody can
# cause without knowing anything; it is counted on its own, so that it cannot hide these.
TELLING = frozenset(
    {
        "unknown_link",
        "link_ended",
        "other_file",
        "other_mac",
        "not_rendered",
        "phone.no_extension",
        "phone.no_server_address",
        "no_server_address",
        "path",
        "unknown_phone",
        "other_model",
        "closed",
        "extension_changed",
        "other_address",
    }
)
# The sender makes up the file name, and it says nothing about what was tried.
ANY_NAME = frozenset({"read_only", "octet_only"})
MAX_PATH = 120

# The part of a link that is secret, also when it is cut off or stands in the wrong place.
_LINK = re.compile(r"(?<![^/])([ps])(/+)[^/]+")
_LONG = re.compile(r"[A-Za-z0-9_-]{20,}")


def hidden_path(path: str) -> str:
    """The path of a request without the token of a link."""
    path = _LINK.sub(r"\1\2<token>", path)
    return _LONG.sub("<token>", path)[:MAX_PATH].replace("\0", "")


class RefusalLimit:
    """In memory; the number of remembered refusals is bounded by the limits per minute."""

    def __init__(self, server: str) -> None:
        self.server = server
        # (kind, address, name, reason) -> time of the report
        self._seen: dict[tuple[bool, str, str, str], float] = {}
        self._dropped = 0
        self._told = -REPEAT_SECONDS

    def allows(self, name: str, ip: str, reason: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        self._seen = {k: t for k, t in self._seen.items() if now - t < REPEAT_SECONDS}
        self._tell(now)
        noise = reason not in TELLING
        key = (noise, ip, "" if reason in ANY_NAME else name, reason)
        if key in self._seen:
            return False
        same = [k for k in self._seen if k[0] == noise]
        if len(same) >= PER_MINUTE or sum(k[1] == ip for k in same) >= PER_ADDRESS:
            self._dropped += 1
            self._tell(now)
            return False
        self._seen[key] = now
        return True

    def _tell(self, now: float) -> None:
        """Says at most once a minute how many refusals were left out."""
        if self._dropped and now - self._told >= REPEAT_SECONDS:
            log.warning("%s: %d refused requests were not logged", self.server, self._dropped)
            self._dropped, self._told = 0, now

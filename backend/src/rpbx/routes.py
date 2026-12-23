"""Outbound route rules shared by the API and the config generator.

A dial pattern is ``prefix`` + ``match``: the caller dials the prefix (e.g. ``9``) and a number
matching ``match`` (Asterisk pattern syntax without the leading ``_``). The prefix is stripped,
``prepend`` is added, and the result is sent to the route's trunks in order.
"""

import re

from rpbx.errors import AppError

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}\Z")
PREFIX_RE = re.compile(r"^[0-9*#]{0,10}\Z")
# Digits, * # +, X (0-9), Z (1-9), N (2-9), [ranges], and . or ! only at the end.
MATCH_RE = re.compile(r"^(?:[0-9*#+XZN]|\[[0-9]+(?:-[0-9])?[0-9]*\]){1,40}[.!]?\Z")
PREPEND_RE = re.compile(r"^\+?[0-9]{0,15}\Z")
CALLER_ID_RE = re.compile(r"^\+?[0-9]{2,20}\Z")
DID_RE = re.compile(r"^\+?[0-9]{1,31}\Z")
MAX_PATTERNS = 20
MAX_TRUNKS = 10

# Number categories, checked by the dialplan context [rpbx-category] (asterisk/config/
# extensions.conf) on the number sent to the trunk. Defaults fit Iran.
CATEGORIES = ("emergency", "local", "mobile", "national", "international")

# Per-extension call permission: the highest category the extension may call (emergency is
# always allowed). International only when an admin sets it for that extension.
PERMISSIONS = ("internal", "local", "mobile", "national", "international")
DEFAULT_PERMISSION = "national"
MAX_OUTBOUND_CALLS = 1000


def validate_permission(value: str) -> str:
    value = value.strip().lower()
    if value not in PERMISSIONS:
        raise AppError(
            422,
            "extension.invalid_call_permission",
            f"Call permission: one of {', '.join(PERMISSIONS)}",
        )
    return value


def validate_max_outbound(value: int | None) -> int | None:
    if value is None:
        return None
    if not 1 <= value <= MAX_OUTBOUND_CALLS:
        raise AppError(
            422,
            "settings.invalid_max_outbound_calls",
            f"Outside calls at the same time: 1-{MAX_OUTBOUND_CALLS} or empty",
        )
    return value


def validate_name(name: str) -> str:
    name = name.strip().lower()
    if not NAME_RE.match(name):
        raise AppError(
            422,
            "route.invalid_name",
            "Route id: 2-32 characters a-z 0-9 _ -, starting with a letter",
        )
    return name


def validate_pattern(prefix: str, match: str, prepend: str) -> dict[str, str]:
    prefix, match, prepend = prefix.strip(), match.strip().upper(), prepend.strip()
    if not PREFIX_RE.match(prefix):
        raise AppError(422, "route.invalid_prefix", "Prefix: up to 10 digits, * or #")
    if not MATCH_RE.match(match):
        raise AppError(
            422,
            "route.invalid_match",
            "Pattern: digits, X Z N, [ranges], and . or ! at the end (e.g. 0X.)",
        )
    if not PREPEND_RE.match(prepend):
        raise AppError(422, "route.invalid_prepend", "Prepend: up to 15 digits, may start with +")
    return {"prefix": prefix, "match": match, "prepend": prepend}


def validate_patterns(patterns: list[dict[str, str]]) -> list[dict[str, str]]:
    if not 1 <= len(patterns) <= MAX_PATTERNS:
        raise AppError(422, "route.invalid_patterns", f"A route needs 1-{MAX_PATTERNS} patterns")
    clean = []
    for p in patterns:
        v = validate_pattern(p.get("prefix", ""), p.get("match", ""), p.get("prepend", ""))
        if v not in clean:
            clean.append(v)
    return clean


def validate_trunk_list(names: list[str]) -> list[str]:
    clean = [n.strip().lower() for n in names]
    if not 1 <= len(clean) <= MAX_TRUNKS or len(set(clean)) != len(clean):
        raise AppError(
            422, "route.invalid_trunks", f"A route needs 1-{MAX_TRUNKS} different trunks"
        )
    return clean


def validate_caller_id(value: str | None, code: str) -> str | None:
    """Caller ID number shown to the called party; None or "" = not set."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not CALLER_ID_RE.match(value):
        raise AppError(422, code, "Caller ID: 2-20 digits, may start with +")
    return value


def validate_did(value: str) -> str:
    value = value.strip().replace(" ", "").replace("-", "")
    if not DID_RE.match(value):
        raise AppError(422, "inbound.invalid_did", "Number: 1-31 digits, may start with +")
    return value

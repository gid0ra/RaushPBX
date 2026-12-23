"""Trunk rules shared by the API, the CLI and the config generator.

Every value ends up in pjsip.conf, so each one is restricted to characters that cannot
break a config line (no ';' comments, quotes, backslashes, whitespace or control chars).
"""

import ipaddress
import re

from rpbx.errors import AppError

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}\Z")
HOST_LABEL_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)\Z")
SIP_USER_RE = re.compile(r"^[A-Za-z0-9._~+-]{1,64}\Z")
FORBIDDEN_LABEL_CHARS = set('"<>;\\') | {chr(c) for c in range(32)} | {chr(127)}
CODECS = ("alaw", "ulaw", "g722", "g729", "opus", "gsm")
DEFAULT_CODECS = "alaw,ulaw"
MAX_CHANNELS = 500


def validate_name(name: str) -> str:
    name = name.strip().lower()
    if not NAME_RE.match(name):
        raise AppError(
            422,
            "trunk.invalid_name",
            "Trunk id: 2-32 characters a-z 0-9 _ -, starting with a letter",
        )
    return name


def validate_label(label: str) -> str:
    label = " ".join(label.split())
    if not 1 <= len(label) <= 64 or any(c in FORBIDDEN_LABEL_CHARS for c in label):
        raise AppError(422, "trunk.invalid_label", 'Name: 1-64 characters, without " < > ; \\')
    return label


def validate_host(host: str) -> str:
    """A DNS name or an IPv4 address (IPv6 is not used by RaushPBX yet)."""
    host = host.strip().lower().rstrip(".")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        addr = None
    if addr is not None:
        if addr.version != 4 or addr.is_unspecified or addr.is_multicast:
            raise AppError(422, "trunk.invalid_host", "Host: an IPv4 address or a DNS name")
        return host
    labels = host.split(".")
    if (
        not 1 <= len(host) <= 253
        or not all(HOST_LABEL_RE.match(label) for label in labels)
        or labels[-1].isdigit()
    ):
        raise AppError(422, "trunk.invalid_host", "Host: an IPv4 address or a DNS name")
    return host


def validate_sip_user(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if not SIP_USER_RE.match(value):
        raise AppError(
            422, f"trunk.invalid_{field}", f"{field}: 1-64 characters without spaces, ; or quotes"
        )
    return value


def validate_password(password: str) -> str:
    """Provider passwords are set by the provider: allow any printable ASCII that is safe
    in pjsip.conf."""
    if not 1 <= len(password) <= 128 or any(
        not (33 <= ord(c) <= 126) or c in ';"\\' for c in password
    ):
        raise AppError(
            422,
            "trunk.invalid_password",
            'Password: 1-128 printable characters, without spaces, ; " or \\',
        )
    return password


def validate_codecs(codecs: list[str] | None) -> str:
    if not codecs:
        return DEFAULT_CODECS
    clean = []
    for c in codecs:
        c = c.strip().lower()
        if c not in CODECS:
            raise AppError(422, "trunk.invalid_codecs", f"Codecs: any of {', '.join(CODECS)}")
        if c not in clean:
            clean.append(c)
    return ",".join(clean)


def validate_max_channels(value: int | None) -> int | None:
    if value is None:
        return None
    if not 1 <= value <= MAX_CHANNELS:
        raise AppError(
            422, "trunk.invalid_max_channels", f"Concurrent calls: 1-{MAX_CHANNELS} or empty"
        )
    return value


def check_credentials(type_: str, username: str | None, has_password: bool) -> None:
    """A registration trunk needs a username and a password."""
    if type_ == "registration" and not (username and has_password):
        raise AppError(
            422,
            "trunk.missing_credentials",
            "A registration trunk needs a username and a password",
        )

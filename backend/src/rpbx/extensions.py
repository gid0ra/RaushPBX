"""Extension rules shared by the API and (later) CSV import and the config generator."""

import itertools
import re
import secrets
import unicodedata
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.auth.passwords import generate_password
from rpbx.errors import AppError
from rpbx.models import Extension

# Characters that are safe inside pjsip.conf values. Must start with a letter or digit, so a
# CSV export never begins a cell with a formula character.
SIP_PASSWORD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._~@#%+=-]{15,63}\Z")
# What may be written to pjsip.conf: the same characters, and from 12 characters, because the
# panel can generate a 12-character password for older Cisco phones (typed ones need 16).
SIP_PASSWORD_CONFIG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._~@#%+=-]{11,63}\Z")
# Forbidden in caller ID names: they would break `callerid = "Name" <1001>` in pjsip.conf.
FORBIDDEN_NAME_CHARS = set('"<>;\\') | {chr(c) for c in range(32)} | {chr(127)}
# Voicemail PIN: digits only (typed on a phone), 4-8 of them.
VOICEMAIL_PIN_RE = re.compile(r"^[0-9]{4,8}\Z")


def validate_number(number: str, minimum: int, maximum: int) -> str:
    if not (number.isascii() and number.isdigit()) or number.startswith("0"):
        raise AppError(422, "extension.invalid_number", "Extension must be digits only")
    if not minimum <= int(number) <= maximum:
        raise AppError(
            422,
            "extension.out_of_range",
            f"Extension must be between {minimum} and {maximum}",
        )
    return number


CALL_WAITING = ("default", "on", "off")


def validate_call_waiting(value: str) -> str:
    value = value.strip().lower()
    if value not in CALL_WAITING:
        raise AppError(
            422,
            "extension.invalid_call_waiting",
            f"Call waiting: one of {', '.join(CALL_WAITING)}",
        )
    return value


RECORDING = ("default", "always", "ask", "never")


def validate_recording(value: str) -> str:
    """The rule of an extension or a queue for recording its calls."""
    value = value.strip().lower()
    if value not in RECORDING:
        raise AppError(
            422, "recording.invalid_rule", f"Recording of calls: one of {', '.join(RECORDING)}"
        )
    return value


def validate_display_name(name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 64 or any(c in FORBIDDEN_NAME_CHARS for c in name):
        raise AppError(
            422,
            "extension.invalid_name",
            'Display name: 1-64 characters, without " < > ; \\',
        )
    return name


def validate_department(name: str) -> str:
    name = " ".join(name.split())
    if len(name) > 64 or any(c in FORBIDDEN_NAME_CHARS for c in name):
        raise AppError(
            422,
            "extension.invalid_department",
            'Department: up to 64 characters, without " < > ; \\',
        )
    return name if _department_key(name) else ""


def _department_key(name: str) -> str:
    """Spaces, half spaces, upper or lower case, and the Arabic forms of two Persian letters make
    no difference."""
    text = unicodedata.normalize("NFKC", name).casefold().replace("ي", "ی").replace("ك", "ک")
    return "".join(c for c in text if not c.isspace() and c not in "\u200c\u200d")


def same_department(name: str, known: Iterable[str]) -> str:
    """The spelling already in use for this department, or ``name`` as it is."""
    key = _department_key(name)
    return next((d for d in known if d == name), None) or next(
        (d for d in known if _department_key(d) == key), name
    )


async def departments(db: AsyncSession, *, without: str | None = None) -> list[str]:
    """In use now; ``without`` = not counting this extension."""
    query = select(Extension.department).where(Extension.department != "")
    if without is not None:
        query = query.where(Extension.number != without)
    return sorted(set(await db.scalars(query)), key=str.casefold)


async def free_number(db: AsyncSession, minimum: int, maximum: int) -> str | None:
    """The lowest number of the range that no extension has; None = all are in use."""
    used = set(await db.scalars(select(Extension.number)))
    return next((str(n) for n in range(minimum, maximum + 1) if str(n) not in used), None)


def validate_sip_password(password: str) -> str:
    if not SIP_PASSWORD_RE.match(password) or not (
        any(c.isalpha() for c in password) and any(c.isdigit() for c in password)
    ):
        raise AppError(
            422,
            "extension.weak_password",
            "SIP password: 16-64 characters, letters and digits, symbols ._~@#%+=- only "
            "(not first)",
        )
    return password


SIP_PASSWORD_LENGTH = 24
# Older Cisco SIP firmware (79xx) is known to refuse long passwords; the panel offers this
# shorter length for an extension used on such a phone (12 alphanumeric chars, ~71 bits).
SHORT_SIP_PASSWORD_LENGTH = 12


def new_sip_password(length: int = SIP_PASSWORD_LENGTH) -> str:
    while True:  # alphanumeric; retry the rare draw without a letter or a digit
        pw = generate_password(length)
        if any(c.isalpha() for c in pw) and any(c.isdigit() for c in pw):
            return pw


def trivial_pin(pin: str, number: str) -> bool:
    """Easy to guess: one digit repeated, a run up or down (1234, 9876), or the extension."""
    steps = {int(b) - int(a) for a, b in itertools.pairwise(pin)}
    return pin == number or (len(steps) == 1 and steps <= {-1, 0, 1})


def validate_voicemail_pin(pin: str, number: str) -> str:
    if not VOICEMAIL_PIN_RE.match(pin):
        raise AppError(422, "extension.invalid_voicemail_pin", "Voicemail PIN: 4-8 digits")
    if trivial_pin(pin, number):
        raise AppError(
            422,
            "extension.trivial_voicemail_pin",
            "Voicemail PIN is too easy to guess (same digit, a run, or the extension number)",
        )
    return pin


def new_voicemail_pin(number: str) -> str:
    while True:
        pin = "".join(secrets.choice("0123456789") for _ in range(6))
        if not trivial_pin(pin, number):
            return pin

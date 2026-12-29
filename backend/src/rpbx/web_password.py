"""The password of a desk phone's own web page (user name "admin"), written into its settings.

A phone's own password comes before the optional default for all phones (off until an admin sets
one). Without either, the settings file says nothing about it and the phone keeps the password it
has. RaushPBX knows only that a phone fetched its file, never that the phone took the password.

What each brand accepts, from its own documents:
- Grandstream (P2): 6 to 25 characters (GXP and GRP security guidelines).
- Yealink (static.security.user_password = admin:<password>): at least 8 characters, three of the
  four kinds, at most 3 equal ones in a row (support FAQ on the admin password); up to 32, and no
  space or colon from a file (administrator guide V86).
- Cisco multiplatform (Admin_Password): 8 to 127 characters, three of the four kinds, no space
  (Webex help, phone features). Written for the 9800 and 8875; older models are not mentioned.
"""

import secrets
import string
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby

from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.models import AppSetting, Phone

DEFAULT_KEY = "phones.web_password"
USER_NAME = "admin"
HIDDEN = "********"  # in the panel's view of a settings file
GENERATED_LENGTH = 16


@dataclass(frozen=True)
class Rule:
    minimum: int
    maximum: int
    kinds: int = 1  # of: small letter, capital letter, digit, other character
    repeats: int | None = None  # equal characters in a row
    refused: str = ""  # besides spaces and what is not printable ASCII


RULES = {
    "grandstream": Rule(6, 25),
    # "#" and quotes: not described for values in a .cfg file, so they are not used.
    "yealink": Rule(8, 32, kinds=3, repeats=3, refused=":#\"'"),
    "cisco-mpp": Rule(8, 127, kinds=3),
}


def _kinds(password: str) -> int:
    groups = (string.ascii_lowercase, string.ascii_uppercase, string.digits)
    found = sum(any(c in group for c in password) for group in groups)
    return found + any(not c.isalnum() for c in password)


def accepted(password: str, rule: Rule) -> bool:
    return (
        rule.minimum <= len(password) <= rule.maximum
        and all("!" <= c <= "~" and c not in rule.refused for c in password)
        and _kinds(password) >= rule.kinds
        and (
            rule.repeats is None or all(len(list(g)) <= rule.repeats for _, g in groupby(password))
        )
    )


def validate(password: str, vendors: Iterable[str]) -> str:
    """The message never repeats the password."""
    for vendor in vendors:
        if vendor not in RULES:
            raise AppError(
                422, "phone.no_web_password", "The web password of this brand cannot be set"
            )
        if not accepted(password, RULES[vendor]):
            raise AppError(
                422, "phone.invalid_web_password", f"This password does not fit {vendor} phones"
            )
    return password


def generate() -> str:
    """Fits every brand."""
    alphabet = string.ascii_letters + string.digits + "-_"
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(GENERATED_LENGTH))
        if password[0].isalnum() and all(accepted(password, r) for r in RULES.values()):
            return password


@dataclass(frozen=True)
class Current:
    """The password a phone gets with its next settings file."""

    password_enc: str
    set_at: datetime
    source: str  # "phone" or "default"


async def default(db: AsyncSession) -> Current | None:
    row = await db.get(AppSetting, DEFAULT_KEY, populate_existing=True)
    if row is None:
        return None
    return Current(
        row.value["password_enc"], datetime.fromisoformat(row.value["set_at"]), "default"
    )


async def store_default(db: AsyncSession, box: SecretBox, password: str | None) -> bool:
    """None = off. True when something changed."""
    row = await db.get(AppSetting, DEFAULT_KEY)
    if password is None:
        if row is None:
            return False
        await db.delete(row)
        return True
    if row is not None and box.decrypt(row.value["password_enc"]) == password:
        return False
    value = {"password_enc": box.encrypt(password), "set_at": datetime.now(UTC).isoformat()}
    if row is None:
        db.add(AppSetting(key=DEFAULT_KEY, value=value))
    else:
        row.value = value
    return True


def current(phone: Phone, default_password: Current | None) -> Current | None:
    if phone.vendor not in RULES:
        return None
    if phone.web_password_enc and phone.web_password_set_at:
        return Current(phone.web_password_enc, phone.web_password_set_at, "phone")
    return default_password


def store(phone: Phone, box: SecretBox, password: str | None) -> bool:
    """Set or remove (None) a phone's own password. True when something changed."""
    if password is None:
        if phone.web_password_enc is None:
            return False
        phone.web_password_enc = None
        phone.web_password_set_at = None
        return True
    validate(password, [phone.vendor])
    if phone.web_password_enc and box.decrypt(phone.web_password_enc) == password:
        return False
    phone.web_password_enc = box.encrypt(password)
    phone.web_password_set_at = datetime.now(UTC)
    return True

"""Password hashing (Argon2id) and generation."""

import secrets
import string
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from rpbx.errors import AppError

_hasher = PasswordHasher()

# Hash of a random value: verified against when the user does not exist, so the response
# time does not reveal whether a username is valid.
DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

MIN_PANEL_PASSWORD_LENGTH = 12
MAX_PANEL_PASSWORD_LENGTH = 256

# Words that people lengthen to twelve characters; digits and signs around them do not count.
_COMMON = frozenset(
    (Path(__file__).parents[1] / "texts" / "common_passwords.txt").read_text("utf-8").split()
)
_RUNS = (
    "01234567890123456789",
    "abcdefghijklmnopqrstuvwxyz",
    "qwertyuiopasdfghjklzxcvbnm",
    "1qaz2wsx3edc4rfv5tgb6yhn7ujm",
)
_AROUND = string.digits + string.punctuation + string.whitespace


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def _is_common(password: str) -> bool:
    text = password.lower()
    if len(set(text)) < 5 or text in _COMMON or text.strip(_AROUND) in _COMMON:
        return True
    return any(text in run or text in run[::-1] for run in _RUNS)


def check_new_password(password: str, username: str, current_hash: str | None = None) -> None:
    """The rule for a password that a person chooses. The message never repeats it."""
    if len(password) < MIN_PANEL_PASSWORD_LENGTH:
        raise AppError(
            422, "password.too_short", f"At least {MIN_PANEL_PASSWORD_LENGTH} characters"
        )
    if len(password) > MAX_PANEL_PASSWORD_LENGTH:
        raise AppError(422, "password.too_long", f"At most {MAX_PANEL_PASSWORD_LENGTH} characters")
    if username.lower() in (password.lower(), password.lower().strip(_AROUND)):
        raise AppError(422, "password.is_username", "The password must not be the user name")
    if _is_common(password):
        raise AppError(422, "password.common", "This password is too easy to guess")
    if current_hash is not None and verify_password(current_hash, password):
        raise AppError(422, "password.same", "This is the present password")


def generate_password(length: int = 24) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))

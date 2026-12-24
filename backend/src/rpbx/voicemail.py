"""Voicemail: mailboxes <extension>@rpbx, one per extension with voicemail turned on.

The PIN is stored encrypted with the extension and rendered into voicemail_rpbx.conf. When a user
changes it on the phone (*97, mailbox options), Asterisk runs ``rpbx-vm-pin set`` (externpass in
voicemail.conf), which writes ``vmpin-<mailbox>.txt`` into the recordings directory. The API
takes it from there (``import_pins``), stores it and renders the mailbox file again, so the new
PIN survives a restart. Asterisk keeps using the new PIN in the meantime.
"""

import asyncio
import contextlib
import logging
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx.audit import audit
from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.extensions import validate_voicemail_pin
from rpbx.models import Extension

log = logging.getLogger(__name__)

CONTEXT = "rpbx"
# Panel name -> Asterisk folder.
FOLDERS = {"new": "INBOX", "old": "Old"}
# msg_id in msgNNNN.txt: "<unix time>-<8 hex digits>".
MSG_ID_RE = re.compile(r"^[0-9]{1,20}-[0-9a-f]{8}\Z")
_CALLERID_RE = re.compile(r'^\s*(?:"(?P<qname>[^"]*)"|(?P<name>[^<]*?))\s*<(?P<num>[^>]*)>\s*$')
_INFO_MAX_BYTES = 4096

PIN_FILE_RE = re.compile(r"^vmpin-([0-9]{1,8})\.txt\Z")
PIN_INTERVAL_SECONDS = 3
# A PIN file is at most a few bytes; anything larger is not ours.
PIN_FILE_MAX_BYTES = 32


async def import_pins(
    sessionmaker: async_sessionmaker[AsyncSession],
    recordings_dir: Path,
    secret_box: SecretBox,
    on_change: Callable[[], None],
) -> int:
    """Store PINs changed on phones. Returns how many were stored.

    A file is removed once its PIN is stored or can never be stored (not a valid PIN, no such
    mailbox). After any other error (e.g. the database is down) it stays for the next pass.
    """
    stored = 0
    for path in sorted(recordings_dir.glob("vmpin-*.txt")):
        match = PIN_FILE_RE.match(path.name)
        if match is None or not path.is_file():
            continue
        number = match.group(1)
        try:
            if await _store_pin(sessionmaker, secret_box, number, path):
                stored += 1
                on_change()
                log.info("voicemail PIN for %s changed on the phone", number)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("voicemail PIN for %s from the phone: not stored yet", number)
            continue
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
    return stored


async def _store_pin(
    sessionmaker: async_sessionmaker[AsyncSession],
    secret_box: SecretBox,
    number: str,
    path: Path,
) -> bool:
    """True when stored, False when the file can never be used."""
    with path.open("rb") as fh:
        pin = fh.read(PIN_FILE_MAX_BYTES + 1).decode("ascii", "replace").strip()
    try:
        validate_voicemail_pin(pin, number)
    except AppError:
        log.warning("voicemail PIN for %s from the phone is not allowed: ignored", number)
        return False
    async with sessionmaker() as db:
        ext = await db.scalar(select(Extension).where(Extension.number == number))
        if ext is None or not ext.voicemail:
            log.warning("voicemail PIN for %s: no such mailbox, ignored", number)
            return False
        ext.voicemail_pin_enc = secret_box.encrypt(pin)
        audit(db, "extension.voicemail_pin_phone", actor="system", target=number)
        await db.commit()
    return True


async def pin_loop(
    sessionmaker: async_sessionmaker[AsyncSession],
    recordings_dir: Path,
    secret_box: SecretBox,
    on_change: Callable[[], None],
) -> None:
    while True:
        await asyncio.sleep(PIN_INTERVAL_SECONDS)
        try:
            await import_pins(sessionmaker, recordings_dir, secret_box, on_change)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("importing voicemail PINs failed")


@dataclass(frozen=True)
class Message:
    id: str
    folder: str  # "new" or "old"
    caller_number: str
    caller_name: str
    received_at: datetime
    duration_seconds: int
    audio: Path


def _info(path: Path) -> dict[str, str]:
    """Key = value lines of a msgNNNN.txt file (written by Asterisk)."""
    with path.open("rb") as fh:
        text = fh.read(_INFO_MAX_BYTES).decode("utf-8", "replace")
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.startswith((";", "[")):
            values[key.strip()] = value.strip()
    return values


def parse_caller(value: str) -> tuple[str, str]:
    """(number, name) from a caller ID such as '"Reception" <1001>', '1001' or 'Unknown'."""
    match = _CALLERID_RE.match(value)
    if match:
        name = match.group("qname") if match.group("qname") is not None else match.group("name")
        return match.group("num").strip(), (name or "").strip()
    value = value.strip()
    if value.lower() in ("", "unknown"):
        return "", ""
    return value, ""


def _message(txt: Path, folder: str) -> Message | None:
    try:
        info = _info(txt)
    except OSError:
        return None
    msg_id = info.get("msg_id", "")
    audio = txt.with_suffix(".wav")
    if not MSG_ID_RE.match(msg_id) or not audio.is_file():
        return None
    try:
        received = datetime.fromtimestamp(int(info.get("origtime", "0")), UTC)
        duration = max(0, int(info.get("duration", "0")))
    except (ValueError, OverflowError):
        return None
    number, name = parse_caller(info.get("callerid", ""))
    return Message(msg_id, folder, number[:40], name[:80], received, duration, audio)


def _folder_dir(root: Path, mailbox: str, folder: str) -> Path:
    return root / CONTEXT / mailbox / FOLDERS[folder]


def list_messages(root: Path, mailbox: str) -> list[Message]:
    """All messages of a mailbox, newest first."""
    out = []
    for folder in FOLDERS:
        directory = _folder_dir(root, mailbox, folder)
        if directory.is_dir():
            for txt in directory.glob("msg[0-9][0-9][0-9][0-9].txt"):
                msg = _message(txt, folder)
                if msg is not None:
                    out.append(msg)
    return sorted(out, key=lambda m: (m.received_at, m.id), reverse=True)


def counts(root: Path, mailbox: str) -> tuple[int, int]:
    """(new, old) number of messages."""
    result = []
    for folder in FOLDERS:
        directory = _folder_dir(root, mailbox, folder)
        result.append(
            sum(1 for _ in directory.glob("msg[0-9][0-9][0-9][0-9].txt"))
            if directory.is_dir()
            else 0
        )
    return result[0], result[1]


def find_message(root: Path, mailbox: str, msg_id: str) -> Message | None:
    if not MSG_ID_RE.match(msg_id):
        return None
    return next((m for m in list_messages(root, mailbox) if m.id == msg_id), None)


def purge_mailbox(directory: str, number: str) -> None:
    """Delete a mailbox directory (messages in every folder, greetings, recorded name), so an
    extension with this number starts empty. Called when an extension is deleted and again
    when one is created. Raises voicemail.unavailable if it fails."""
    if not directory:
        return
    mailbox = Path(directory) / CONTEXT / number
    try:
        if mailbox.is_symlink():
            mailbox.unlink()
        elif mailbox.exists():
            shutil.rmtree(mailbox)
    except OSError as exc:
        raise AppError(
            503, "voicemail.unavailable", f"The mailbox of {number} could not be deleted"
        ) from exc

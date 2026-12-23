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
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx.audit import audit
from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.extensions import validate_voicemail_pin
from rpbx.models import Extension

log = logging.getLogger(__name__)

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

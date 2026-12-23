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
from rpbx.extensions import VOICEMAIL_PIN_RE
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
    """Store PINs changed on phones. Returns how many were stored."""
    stored = 0
    for path in sorted(recordings_dir.glob("vmpin-*.txt")):
        match = PIN_FILE_RE.match(path.name)
        if match is None or not path.is_file():
            continue
        number = match.group(1)
        try:
            with path.open("rb") as fh:
                pin = fh.read(PIN_FILE_MAX_BYTES + 1).decode("ascii", "replace").strip()
            if not VOICEMAIL_PIN_RE.match(pin):
                log.warning("voicemail PIN for %s from the phone is not 4-8 digits", number)
                continue
            async with sessionmaker() as db:
                ext = await db.scalar(select(Extension).where(Extension.number == number))
                if ext is None or not ext.voicemail:
                    log.warning("voicemail PIN for %s: no such mailbox, ignored", number)
                    continue
                ext.voicemail_pin_enc = secret_box.encrypt(pin)
                audit(db, "extension.voicemail_pin_phone", actor="system", target=number)
                await db.commit()
            stored += 1
            on_change()
            log.info("voicemail PIN for %s changed on the phone", number)
        except OSError as exc:
            log.warning("voicemail PIN file %s: %s", path.name, exc)
        finally:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)
    return stored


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

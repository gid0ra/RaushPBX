"""Sound library: prompts for voice menus.

Audio is uploaded in the panel or recorded on a phone (*77) and converted with ffmpeg into the
two files Asterisk plays: ``sound-<id>.wav`` (8 kHz) and ``sound-<id>.wav16`` (16 kHz, used for
G.722 phones and by the browser). Files are written by the API into the sounds directory, which
Asterisk mounts read-only.

Recording by phone: an admin arms it for one sound and one extension for a few minutes. The
generated dialplan then lets that extension dial *77; Asterisk records into the recordings
directory and renames the file to ``<sound id>-<token>-<call id>.ok.wav`` when the caller keeps
it. The token is new for every arming, so a recording from an earlier arming (or another
extension) is never taken. The API picks such files up (``import_loop``), converts them like an
upload and disarms.
"""

import asyncio
import contextlib
import logging
import os
import re
import secrets
import shutil
import tempfile
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import prompt_files
from rpbx.audit import audit
from rpbx.errors import AppError
from rpbx.extensions import FORBIDDEN_NAME_CHARS
from rpbx.models import AppSetting, Extension, Sound

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 300
MIN_SECONDS = 0.2
CONVERT_TIMEOUT_SECONDS = 120
# How long a "record by phone" stays armed.
RECORD_WINDOW = timedelta(minutes=10)
RECORDING_KEY = "sounds.recording"
# A system prompt instead of a sound of the library: *77 needs a number, no sound ever has this one.
PROMPT_RECORDING_ID = 999_999_999
# Recordings that were not kept (caller hung up before saving) are removed after this long.
STALE_RECORDING_SECONDS = 3600
IMPORT_INTERVAL_SECONDS = 3
FILE_MODE = 0o640
# Name Asterisk plays a sound by (sounds directory mounted at /var/lib/asterisk/sounds/rpbx).
ASTERISK_DIR = "rpbx"

_RECORDED_RE = re.compile(r"^([0-9]{1,9})-([0-9]{9})-([0-9]{1,32})\.ok\.wav\Z")
# Upper bound for each converted file (16 kHz 16-bit mono for MAX_SECONDS + 1, plus headers).
_MAX_OUTPUT_BYTES = 32_000 * (MAX_SECONDS + 2)
# Two conversions at a time at most; ffmpeg is the heavy part.
_convert_slots = asyncio.Semaphore(2)


def asterisk_name(sound_id: int) -> str:
    return f"{ASTERISK_DIR}/sound-{sound_id}"


def file_paths(directory: Path, sound_id: int) -> tuple[Path, Path]:
    """(8 kHz file, 16 kHz file) of a sound."""
    return directory / f"sound-{sound_id}.wav", directory / f"sound-{sound_id}.wav16"


def validate_label(value: str) -> str:
    value = " ".join((value or "").split())
    if not 1 <= len(value) <= 64 or any(c in FORBIDDEN_NAME_CHARS for c in value):
        raise AppError(422, "sound.invalid_label", 'Name: 1-64 characters, without " < > ; \\')
    return value


def detect_format(head: bytes) -> str:
    """The ffmpeg demuxer for a file, from its first bytes. Only these formats are opened, so
    ffmpeg never guesses (and never reaches playlists, network protocols or images)."""
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"fLaC":
        return "flac"
    if head[4:8] == b"ftyp":
        return "mov"  # m4a / mp4 audio (phone voice memos)
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "mp3"
    raise AppError(422, "sound.unsupported_format", "Use a WAV, MP3, OGG, M4A or FLAC audio file")


# Files from telephone systems have no header: only the ending of the name says what they are.
_PHONE_FORMATS = {
    "ulaw": "mulaw", "ul": "mulaw", "pcm": "mulaw", "alaw": "alaw", "al": "alaw",
    "gsm": "gsm", "g722": "g722",
}  # fmt: skip


def detect_named(head: bytes, filename: str) -> str:
    """Like ``detect_format``, and the formats of telephone systems by the ending of the name."""
    phone = _PHONE_FORMATS.get(Path(filename).suffix[1:].lower())
    try:
        found = detect_format(head)
    except AppError:
        if phone is None:
            raise AppError(
                422,
                "prompts.unsupported_format",
                "Use a WAV, MP3, OGG, M4A, FLAC, ULAW, ALAW, GSM or G722 audio file",
            ) from None
        return phone
    # The first bytes of a file without a header can look like MP3; the others are clear.
    return phone if phone and found == "mp3" else found


def _duration_ms(path: Path) -> int:
    with wave.open(str(path), "rb") as w:
        return round(w.getnframes() * 1000 / w.getframerate())


async def _decode(source: Path, fmt: str, outputs: dict[int, Path], max_seconds: int) -> None:
    """Write ``source`` as WAV (16 bit, mono) with each of the sample rates of ``outputs``."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise AppError(503, "sound.converter_missing", "ffmpeg is not installed")
    # Files without a header: G.711 is always 8 kHz, mono.
    raw = ["-ar", "8000"] if fmt in ("mulaw", "alaw") else []
    args = [
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        # Input option: anything longer than the limit is read only just past it (for all
        # outputs) and refused by the caller; -fs bounds each output file as well.
        "-protocol_whitelist", "file", "-t", str(max_seconds + 1), "-f", fmt, *raw,
        "-i", str(source), "-vn", "-sn", "-dn",
    ]  # fmt: skip
    for rate, path in outputs.items():
        args += [
            "-map", "0:a:0", "-ac", "1", "-ar", str(rate), "-c:a", "pcm_s16le",
            "-fs", str(_MAX_OUTPUT_BYTES), "-f", "wav", str(path),
        ]  # fmt: skip
    async with _convert_slots:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
        try:
            _, err = await asyncio.wait_for(proc.communicate(), CONVERT_TIMEOUT_SECONDS)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise AppError(422, "sound.convert_failed", "Converting took too long") from None
    if proc.returncode != 0 or not all(path.exists() for path in outputs.values()):
        log.info("ffmpeg could not convert a %s file: %s", fmt, err.decode(errors="replace")[-300:])
        raise AppError(422, "sound.invalid_file", "This file has no audio that can be used")


def _usable_ms(path: Path, max_seconds: int, too_long: str = "sound.too_long") -> int:
    """The length in milliseconds. AppError for a file that is too long or has no audio."""
    try:
        duration = _duration_ms(path)
    except (wave.Error, EOFError, ZeroDivisionError):
        raise AppError(
            422, "sound.invalid_file", "This file has no audio that can be used"
        ) from None
    if duration > max_seconds * 1000:
        raise AppError(422, too_long, f"At most {max_seconds} seconds")
    if duration < MIN_SECONDS * 1000:
        raise AppError(422, "sound.invalid_file", "This file has no audio that can be used")
    return duration


async def to_phone_wav(
    source: Path, fmt: str, target: Path, max_seconds: int, too_long: str
) -> int:
    """Convert to one 8 kHz file. ``too_long``: error code for more than the limit. Returns the
    length in milliseconds."""
    await _decode(source, fmt, {8000: target}, max_seconds)
    return _usable_ms(target, max_seconds, too_long)


async def convert(source: Path, fmt: str, directory: Path, sound_id: int) -> int:
    """Convert ``source`` into the sound's two files (replaced atomically). Returns the length
    in milliseconds. Raises AppError for files that are not usable audio."""
    target8, target16 = file_paths(directory, sound_id)
    with tempfile.TemporaryDirectory(dir=directory, prefix=".convert-") as tmp:
        out8, out16 = Path(tmp, "a.wav"), Path(tmp, "b.wav")
        await _decode(source, fmt, {8000: out8, 16000: out16}, MAX_SECONDS)
        duration = _usable_ms(out8, MAX_SECONDS)
        for src, dst in ((out8, target8), (out16, target16)):
            os.chmod(src, FILE_MODE)  # readable by the asterisk group (setgid directory)
            os.replace(src, dst)
    return duration


def delete_files(directory: Path, sound_id: int) -> None:
    for path in file_paths(directory, sound_id):
        path.unlink(missing_ok=True)


# ---------------------------------------------------------------------- record by phone
@dataclass(frozen=True)
class Recording:
    sound_id: int
    extension: str
    until: datetime
    # Random, new for every arming; part of the recording's file name.
    token: str
    # For a system prompt: where the recording waits for its confirmation (rpbx.prompt_files).
    pending: str | None = None


async def current_recording(db: AsyncSession, now: datetime | None = None) -> Recording | None:
    """The armed recording, or None (also when it has expired)."""
    row = await db.get(AppSetting, RECORDING_KEY)
    if row is None or not isinstance(row.value, dict):
        return None
    try:
        rec = Recording(
            int(row.value["sound_id"]),
            str(row.value["extension"]),
            datetime.fromisoformat(row.value["until"]),
            str(row.value["token"]),
            row.value.get("pending"),
        )
    except (KeyError, TypeError, ValueError):
        return None
    valid = rec.extension.isdigit() and len(rec.token) == 9 and rec.token.isdigit()
    if rec.pending is not None:
        valid = valid and bool(re.fullmatch(r"[0-9a-f]{32}", str(rec.pending)))
    if not valid or rec.until <= (now or datetime.now(UTC)):
        return None
    return rec


async def arm_recording(
    db: AsyncSession, sound_id: int, extension: str, pending: str | None = None
) -> Recording:
    """Let ``extension`` record a sound with *77 for a few minutes, or a system prompt
    (``pending``). The caller commits and asks for an apply."""
    ext = await db.scalar(select(Extension).where(Extension.number == extension))
    if ext is None or not ext.enabled:
        raise AppError(422, "sound.invalid_extension", "Choose an enabled extension to record with")
    until = (datetime.now(UTC) + RECORD_WINDOW).replace(microsecond=0)
    token = f"{secrets.randbelow(10**9):09d}"
    value = {
        "sound_id": sound_id,
        "extension": extension,
        "until": until.isoformat(),
        "token": token,
    }
    if pending:
        value["pending"] = pending
    row = await db.get(AppSetting, RECORDING_KEY)
    if row is None:
        db.add(AppSetting(key=RECORDING_KEY, value=value))
    else:
        row.value = value
    return Recording(sound_id, extension, until, token, pending)


async def disarm_recording(db: AsyncSession) -> bool:
    """Returns True when something was armed (the caller commits and asks for an apply)."""
    row = await db.get(AppSetting, RECORDING_KEY)
    if row is None:
        return False
    await db.delete(row)
    return True


async def import_recordings(
    sessionmaker: async_sessionmaker[AsyncSession],
    sounds_dir: Path,
    recordings_dir: Path,
    on_change: Callable[[], None],
    now: float | None = None,
) -> int:
    """Take kept phone recordings into the library. Returns how many were imported."""
    now = time.time() if now is None else now
    imported = 0
    for path in sorted(recordings_dir.iterdir()):
        if not path.is_file():
            continue
        match = _RECORDED_RE.match(path.name)
        if match is None:
            # Not kept (yet): the caller may still be listening; remove it once it is old.
            with contextlib.suppress(OSError):
                if now - path.stat().st_mtime > STALE_RECORDING_SECONDS:
                    path.unlink()
            continue
        sound_id, token = int(match.group(1)), match.group(2)
        try:
            async with sessionmaker() as db:
                rec = await current_recording(db)
                armed = rec is not None and rec.sound_id == sound_id and rec.token == token
                if rec is not None and armed and rec.pending:
                    await _import_prompt(path, sounds_dir, rec.pending)
                    await disarm_recording(db)
                    await db.commit()
                    imported += 1
                    on_change()
                    continue
                sound = await db.get(Sound, sound_id)
                if rec is None or not armed or sound is None:
                    log.warning("phone recording %s is not armed in the panel: removed", path.name)
                    continue
                duration = await convert(path, "wav", sounds_dir, sound_id)
                sound.duration_ms = duration
                sound.source = "phone"
                sound.version += 1
                await disarm_recording(db)
                audit(
                    db,
                    "sound.record",
                    actor="system",
                    target=f"sound:{sound_id}",
                    details={"extension": rec.extension, "duration_ms": duration},
                )
                await db.commit()
                imported += 1
                on_change()
                log.info("phone recording for sound %s saved (%d ms)", sound_id, duration)
        except AppError as exc:
            log.warning("phone recording %s not usable: %s", path.name, exc.code)
        finally:
            path.unlink(missing_ok=True)
    return imported


async def _import_prompt(path: Path, sounds_dir: Path, pending: str) -> None:
    """The recording waits until the admin has heard it in the panel; nothing is used yet."""
    folder = prompt_files.pending_dir(sounds_dir) / pending
    try:
        await to_phone_wav(
            path, "wav", folder / "before.wav", prompt_files.MAX_SECONDS, "prompts.too_long"
        )
        await asyncio.to_thread(prompt_files.fill_pending, sounds_dir, pending)
    except AppError as exc:
        await asyncio.to_thread(prompt_files.fail_pending, sounds_dir, pending, exc.code)


async def import_loop(
    sessionmaker: async_sessionmaker[AsyncSession],
    sounds_dir: Path,
    recordings_dir: Path,
    on_change: Callable[[], None],
) -> None:
    while True:
        await asyncio.sleep(IMPORT_INTERVAL_SECONDS)
        try:
            await import_recordings(sessionmaker, sounds_dir, recordings_dir, on_change)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("importing phone recordings failed")

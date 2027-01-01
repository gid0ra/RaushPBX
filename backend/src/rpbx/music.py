"""Hold music: a library of music for waiting callers (queues) and calls on hold.

Every track is converted to one 8 kHz file (what a caller from outside hears) of the same
loudness, ``music/<random name>.wav`` in the sounds directory, which Asterisk mounts read-only.
Each music becomes one Asterisk music class in ``musiconhold_rpbx.conf``.

A caller who is waiting keeps the class the call began with and opens its files one after the
other. So files are never replaced, and those no longer used stay for a day (``cleanup``).
"""

import asyncio
import contextlib
import hashlib
import logging
import math
import os
import re
import secrets
import tempfile
import time
import wave
from collections.abc import Collection
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import recordings, sounds, voices
from rpbx.errors import AppError
from rpbx.models import AppSetting, CallQueue, Music, MusicTrack

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_SECONDS = 600
MAX_TRACKS = 20
# All converted tracks together; they are part of every backup.
MAX_LIBRARY_BYTES = 100 * 1024 * 1024
# A little below the voice of the system prompts.
TARGET_DB = recordings.TARGET_DB - 4
# The quiet parts of a track do not count for its loudness.
RANGE_DB = 30.0
SILENT_DB = -60.0
HOLD_KEY = "music.hold"
FOLDER = "music"
KEEP_UNUSED_SECONDS = 24 * 3600
CLEANUP_INTERVAL_SECONDS = 3600

_FILE_RE = re.compile(r"[0-9a-f]{32}")
_FRAME = recordings.FRAME
# Held until the end of the transaction while a track is added (pg_advisory_xact_lock).
_ADD_LOCK = 278_001


def folder(sounds_dir: Path) -> Path:
    return sounds_dir / FOLDER


def file_path(sounds_dir: Path, name: str) -> Path:
    if not _FILE_RE.fullmatch(name):
        raise ValueError(f"invalid music file {name!r}")
    return folder(sounds_dir) / f"{name}.wav"


def track_label(filename: str) -> str:
    """A name for a new track from the name of the uploaded file."""
    stem = Path(filename.replace("\\", "/")).stem
    clean = "".join(
        c if c.isprintable() and c not in sounds.FORBIDDEN_NAME_CHARS else " " for c in stem
    )
    return " ".join(clean.split())[:64].strip() or "-"


# ---------------------------------------------------------------------- loudness
def _gain(path: Path) -> float:
    """The factor that brings a track to TARGET_DB without clipping."""
    powers: list[float] = []
    peak = 1
    with wave.open(str(path), "rb") as w:
        while data := w.readframes(_FRAME * 100):
            audio = recordings.samples(data)
            peak = max(peak, max(audio), -min(audio))
            powers += [
                sum(x * x for x in audio[i : i + _FRAME]) / _FRAME / 32768**2
                for i in range(0, len(audio) - _FRAME + 1, _FRAME)
            ]
    top = max(powers, default=0.0)
    if top <= 10 ** (SILENT_DB / 10):
        raise AppError(422, "music.silent", "This file is silent")
    loud = [p for p in powers if p > top / 10 ** (RANGE_DB / 10)]
    level = 10 * math.log10(sum(loud) / len(loud))
    limit = 32768 * 10 ** (recordings.PEAK_DB / 20) / peak
    return min(10 ** ((TARGET_DB - level) / 20), limit)


def same_loudness(source: Path, target: Path) -> None:
    gain = _gain(source)
    with wave.open(str(source), "rb") as src, wave.open(str(target), "wb") as dst:
        dst.setnchannels(1)
        dst.setsampwidth(2)
        dst.setframerate(src.getframerate())
        while data := src.readframes(_FRAME * 100):
            audio = recordings.samples(data)
            for i, x in enumerate(audio):
                audio[i] = round(x * gain)
            dst.writeframes(recordings.to_pcm(audio))


# ---------------------------------------------------------------------- files
async def convert(source: Path, fmt: str, sounds_dir: Path) -> tuple[str, int, int]:
    """Make the file of a new track. Returns (name, length in ms, bytes)."""
    directory = folder(sounds_dir)
    directory.mkdir(exist_ok=True)
    os.chmod(directory, voices.DIR_MODE)  # read by the asterisk group
    name = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(dir=directory, prefix=".convert-") as tmp:
        raw, out = Path(tmp, "raw.wav"), Path(tmp, "out.wav")
        duration = await sounds.to_phone_wav(source, fmt, raw, MAX_SECONDS, "music.too_long")
        await asyncio.to_thread(same_loudness, raw, out)
        os.chmod(out, sounds.FILE_MODE)
        size = out.stat().st_size
        os.replace(out, file_path(sounds_dir, name))
    return name, duration, size


def release_files(sounds_dir: Path, names: list[str]) -> None:
    """Tracks were removed: calls may still play them, so their day begins now (``cleanup``)."""
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            os.utime(file_path(sounds_dir, name))


def cleanup(sounds_dir: Path, used: set[str], now: float | None = None) -> int:
    """Delete the files of no track that are older than a day. Returns how many."""
    now = time.time() if now is None else now
    removed = 0
    for path in folder(sounds_dir).glob("*.wav"):
        if not _FILE_RE.fullmatch(path.stem) or path.stem in used:
            continue
        if now - path.stat().st_mtime > KEEP_UNUSED_SECONDS:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


async def cleanup_loop(sessionmaker: async_sessionmaker[AsyncSession], sounds_dir: Path) -> None:
    while True:
        try:
            async with sessionmaker() as db:
                used = set(await db.scalars(select(MusicTrack.file)))
            await asyncio.to_thread(cleanup, sounds_dir, used)
        except Exception:
            log.exception("removing unused music files failed")
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


# ---------------------------------------------------------------------- database
async def used_bytes(db: AsyncSession) -> int:
    return int(await db.scalar(select(func.coalesce(func.sum(MusicTrack.bytes), 0))) or 0)


async def check_room(db: AsyncSession, music_id: int, size: int = 1) -> int:
    """Refuse a track of ``size`` bytes that does not fit. Returns the position for it. Until the
    end of the transaction no other track can be added."""
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _ADD_LOCK})
    count, last = (
        await db.execute(
            select(func.count(), func.coalesce(func.max(MusicTrack.position), 0)).where(
                MusicTrack.music_id == music_id
            )
        )
    ).one()
    if count >= MAX_TRACKS:
        raise AppError(409, "music.too_many_tracks", f"At most {MAX_TRACKS} tracks")
    if await used_bytes(db) + size > MAX_LIBRARY_BYTES:
        raise AppError(
            409,
            "music.library_full",
            f"The library holds at most {MAX_LIBRARY_BYTES // 1024**2} MB. Delete music first",
        )
    return last + 1


async def hold_music(db: AsyncSession) -> int | None:
    """The music for calls on hold; None = the music of the Asterisk image."""
    row = await db.get(AppSetting, HOLD_KEY)
    value = row.value if row else None
    return value if type(value) is int else None


async def choose(db: AsyncSession, music_id: int | None, ready: Collection[str] = ()) -> int | None:
    """Check music that a queue or calls on hold shall play. It cannot be deleted until the end
    of the transaction. ``ready``: ids of the ready-made music in this image."""
    if music_id is None:
        return None
    music = await db.scalar(select(Music).where(Music.id == music_id).with_for_update(read=True))
    if music is None or (music.ready and music.ready not in ready):
        raise AppError(422, "music.not_found", "This music no longer exists")
    if not music.tracks and not music.ready:
        raise AppError(422, "music.empty", "This music has no track yet")
    return music.id


async def queues_using(db: AsyncSession) -> dict[int, list[str]]:
    """Music id -> numbers of the queues that have chosen it."""
    out: dict[int, list[str]] = {}
    rows = await db.execute(
        select(CallQueue.music_id, CallQueue.number)
        .where(CallQueue.music_id.is_not(None))
        .order_by(CallQueue.number)
    )
    for music_id, number in rows:
        out.setdefault(music_id, []).append(number)
    return out


def play_order(music: Music) -> list[str]:
    """The files in the order of the music class. Shuffled: always the same mixed order, so an
    apply without a change stays one; callers start at different tracks. (Asterisk's own random
    order plays the same track several times in a row.)"""
    files = [t.file for t in music.tracks]
    if not music.shuffle:
        return files
    mixed = sorted(files, key=lambda f: hashlib.sha256(f"{music.id}:{f}".encode()).digest())
    return mixed[::-1] if mixed == files else mixed

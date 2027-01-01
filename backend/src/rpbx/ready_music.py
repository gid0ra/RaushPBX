"""Ready-made hold music, part of the image.

``music.json`` (in Git, ``backend/music``) says what there is; the audio is not in Git and is put
into the image by ``python -m rpbx.ready_music``, like the voices. Each has a row in ``music``
(migration) with its id in ``ready``, so queues and calls on hold choose it like any other music.
Without its audio it is not offered, and whoever has chosen it plays the music of Asterisk.

Asterisk plays copies in ``<sounds>/.ready-music``. Backups leave out hidden folders, and a restore
leaves them alone. The name of a copy comes from its content, so a copy is never replaced.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import wave
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import music, sounds, voices
from rpbx.models import AppSetting, Music

log = logging.getLogger(__name__)

FOLDER = ".ready-music"
DESCRIPTION = "music.json"
# Chosen for queues and calls on hold in a new installation.
PRESELECTED = "handpan"
# What a new queue begins with; not set (the standard music) in installations from before.
QUEUE_KEY = "music.new_queue"
# Asterisk 24.0 never plays the last 44 bytes of a WAV file: it counts the header as audio. In a
# loop that is a jump of 3 ms, so the files go on for that long (measured in a call).
UNPLAYED_FRAMES = 22

_ID_RE = re.compile(r"[a-z0-9-]{1,32}")


@dataclass(frozen=True)
class Tune:
    id: str
    names: dict[str, str]
    path: Path
    file: str  # name of the copy for Asterisk, without ending
    duration_ms: int


def describe(folder: Path) -> list[dict]:
    """The entries of music.json. ValueError when one does not make sense."""
    entries = json.loads((folder / DESCRIPTION).read_text(encoding="utf-8"))
    for e in entries:
        names = e["names"]
        if not (
            _ID_RE.fullmatch(e["id"])
            and re.fullmatch(r"[\w-]+\.flac", e["file"])
            and re.fullmatch(r"[0-9a-f]{64}", e["sha256"])
            and "en" in names
            and all(isinstance(n, str) and n for n in names.values())
        ):
            raise ValueError(f"{DESCRIPTION}: wrong entry {e.get('id')!r}")
    return entries


@lru_cache(maxsize=4)
def installed(directory: str) -> tuple[Tune, ...]:
    """The music with its audio, in the order of the description. Part of the image: read once."""
    if not directory or not Path(directory, DESCRIPTION).is_file():
        return ()
    found = []
    for e in describe(Path(directory)):
        path = Path(directory, f"{e['id']}.wav")
        if path.is_file():
            with wave.open(str(path), "rb") as w:
                duration = round(w.getnframes() * 1000 / w.getframerate())
            name = hashlib.sha256(path.read_bytes()).hexdigest()[:32]
            found.append(Tune(e["id"], e["names"], path, name, duration))
    return tuple(found)


def publish(tunes: Iterable[Tune], sounds_dir: Path) -> None:
    """Put the copies for Asterisk in place."""
    folder = sounds_dir / FOLDER
    for tune in tunes:
        target = folder / f"{tune.file}.wav"
        if target.is_file() and target.stat().st_size == tune.path.stat().st_size:
            continue
        folder.mkdir(exist_ok=True)
        os.chmod(folder, voices.DIR_MODE)
        voices.write(target, tune.path.read_bytes())


async def preselect(db: AsyncSession, tunes: Collection[Tune]) -> int | None:
    """The music a new installation begins with; None when it is not in this image."""
    if all(t.id != PRESELECTED for t in tunes):
        return None
    return await db.scalar(select(Music.id).where(Music.ready == PRESELECTED))


async def for_new_queue(db: AsyncSession, tunes: Collection[Tune]) -> int | None:
    value = await db.scalar(select(AppSetting.value).where(AppSetting.key == QUEUE_KEY))
    if type(value) is not int:
        return None
    return await db.scalar(
        select(Music.id).where(Music.id == value, Music.ready.in_([t.id for t in tunes]))
    )


# ---------------------------------------------------------------------- into the image
async def convert(source: Path, target: Path) -> None:
    """Like an uploaded track, but the end still fits the beginning: the filters of the conversion
    need the audio before and after, so it runs over three rounds and the middle one is kept."""
    with tempfile.TemporaryDirectory() as tmp:
        one, rounds, phone, cut = (Path(tmp, f"{n}.wav") for n in ("one", "rounds", "phone", "cut"))
        with source.open("rb") as fh:
            rate = int.from_bytes(fh.read(21)[18:21], "big") >> 4  # from the FLAC header
        await sounds._decode(source, "flac", {rate: one}, music.MAX_SECONDS)
        with wave.open(str(one), "rb") as src, wave.open(str(rounds), "wb") as dst:
            dst.setparams(src.getparams())
            length = src.getnframes() / src.getframerate()
            data = src.readframes(src.getnframes())
            for _ in range(3):
                dst.writeframes(data)
        await sounds.to_phone_wav(rounds, "wav", phone, 3 * music.MAX_SECONDS, "music.too_long")
        with wave.open(str(phone), "rb") as src, wave.open(str(cut), "wb") as dst:
            dst.setparams(src.getparams())
            frames = round(length * src.getframerate())
            src.setpos(frames)
            dst.writeframes(src.readframes(frames + UNPLAYED_FRAMES))
        music.same_loudness(cut, target)


async def build(source: Path, target: Path) -> list[str]:
    """Copy the description and licenses from ``source`` to ``target``, and convert the audio that
    is there. Returns the ids of the music with audio."""
    done = []
    (target / "licenses").mkdir(parents=True, exist_ok=True)
    (target / DESCRIPTION).write_bytes((source / DESCRIPTION).read_bytes())
    for text in sorted((source / "licenses").glob("*.txt")):
        (target / "licenses" / text.name).write_bytes(text.read_bytes())
    for e in describe(source):
        audio = source / e["file"]
        if not audio.is_file():
            continue
        if hashlib.sha256(audio.read_bytes()).hexdigest() != e["sha256"]:
            raise ValueError(f"{audio.name}: wrong checksum")
        await convert(audio, target / f"{e['id']}.wav")
        done.append(e["id"])
    return done


if __name__ == "__main__":
    names = asyncio.run(build(Path(sys.argv[1]), Path(sys.argv[2])))
    print("ready-made hold music:", ", ".join(names) or "none")

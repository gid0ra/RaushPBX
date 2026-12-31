"""The admin's own files for single system prompts, and the list of all prompts.

``texts/prompts.json`` has every prompt that RaushPBX plays, with the words to say. ``no`` is the
row of the recording sheet: it always means the same prompt, new ones go to the end.

Own files are in ``<sounds>/prompts/<voice id>/current`` and ``previous``. A package is never
changed. No file in ``current`` means the default, so there are always two versions to swap: the one
in use and the one before it, and each of them may be the default. ``voices.assemble`` decides
what callers hear.

A new sound first waits in ``.pending/<token>``, as it came and prepared (``rpbx.recordings``),
until the admin has heard it and takes one of them.
"""

import io
import json
import os
import re
import secrets
import shutil
import time
import wave
from dataclasses import asdict, dataclass
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import BinaryIO

from rpbx import recordings, voices
from rpbx.errors import AppError

FOLDER = "prompts"
PENDING = ".pending"
PENDING_SECONDS = 3600
MAX_PENDING = 50
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 60

_TOKEN_RE = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True)
class Prompt:
    no: int
    name: str
    area: str
    tone: str
    texts: dict[str, str]


@lru_cache(maxsize=1)
def table() -> tuple[Prompt, ...]:
    rows = json.loads((files("rpbx") / "texts" / "prompts.json").read_text("utf-8"))
    return tuple(
        Prompt(r["no"], r["name"], r["area"], r["tone"],
               {k: v for k, v in r.items() if k in ("fa", "en")})
        for r in rows
    )  # fmt: skip


def listed(language: str) -> tuple[Prompt, ...]:
    return tuple(p for p in table() if language in p.texts)


# ---------------------------------------------------------------------- own files
def own_dir(sounds_dir: Path, voice_id: str) -> Path:
    return sounds_dir / FOLDER / voice_id


def _file(sounds_dir: Path, voice_id: str, version: str, name: str) -> Path:
    return own_dir(sounds_dir, voice_id) / version / f"{name}.wav"


def own_files(sounds_dir: Path, voice_id: str, version: str = "current") -> dict[str, Path]:
    """{prompt: file} of the admin. Only names of the list count."""
    folder = own_dir(sounds_dir, voice_id) / version
    if not folder.is_dir():
        return {}
    paths = {p.name: folder / f"{p.name}.wav" for p in table()}
    return {name: path for name, path in paths.items() if path.is_file()}


def replace(sounds_dir: Path, voice_id: str, name: str, new: Path) -> None:
    """Use ``new`` (it is moved); what was in use becomes the previous version."""
    current = _file(sounds_dir, voice_id, "current", name)
    previous = _file(sounds_dir, voice_id, "previous", name)
    make_folders(sounds_dir, current, previous)
    # Never without a usable state in between: "previous" first, then one step for "current".
    if current.is_file():
        copy = previous.with_name(f".new-{secrets.token_hex(8)}")
        shutil.copy2(current, copy)
        os.replace(copy, previous)
    else:
        previous.unlink(missing_ok=True)
    os.chmod(new, voices.FILE_MODE)
    os.replace(new, current)


def swap(sounds_dir: Path, voice_id: str, name: str) -> None:
    """Back to the previous version, and the other way round. A missing file is the default."""
    current = _file(sounds_dir, voice_id, "current", name)
    previous = _file(sounds_dir, voice_id, "previous", name)
    if not current.is_file() and not previous.is_file():
        raise AppError(409, "prompts.no_previous", "This prompt was never replaced")
    make_folders(sounds_dir, current, previous)
    aside = current.with_name(f".new-{secrets.token_hex(8)}")
    if current.is_file():
        os.replace(current, aside)
    if previous.is_file():
        os.replace(previous, current)
    if aside.is_file():
        os.replace(aside, previous)


def use_default(sounds_dir: Path, voice_id: str, name: str) -> bool:
    """Back to the default; the own file becomes the previous version."""
    current = _file(sounds_dir, voice_id, "current", name)
    if not current.is_file():
        return False
    previous = _file(sounds_dir, voice_id, "previous", name)
    make_folders(sounds_dir, previous)
    os.replace(current, previous)
    return True


def make_folders(sounds_dir: Path, *paths: Path) -> None:
    for path in paths:
        missing = []
        folder = path.parent
        while folder != sounds_dir and not folder.is_dir():
            missing.append(folder)
            folder = folder.parent
        for folder in reversed(missing):
            folder.mkdir(exist_ok=True)
            os.chmod(folder, voices.DIR_MODE)


# ---------------------------------------------------------------------- a sound that waits
@dataclass(frozen=True)
class Pending:
    token: str
    voice: str
    name: str
    before: recordings.Report
    after: recordings.Report


def pending_dir(sounds_dir: Path) -> Path:
    return sounds_dir / FOLDER / PENDING


def tidy(sounds_dir: Path, now: float | None = None) -> None:
    """Remove sounds nobody confirmed."""
    now = time.time() if now is None else now
    folder = pending_dir(sounds_dir)
    if not folder.is_dir():
        return
    # A voice that is just being changed is finished first (rpbx.own_voices).
    entries = sorted((p.stat().st_mtime, p) for p in folder.iterdir() if not (p / "old").exists())
    for i, (changed, path) in enumerate(entries):
        if now - changed > PENDING_SECONDS or len(entries) - i >= MAX_PENDING:
            shutil.rmtree(path, ignore_errors=True)


def read_wav(path: Path | BinaryIO) -> bytes:
    with wave.open(str(path) if isinstance(path, Path) else path, "rb") as w:
        if (w.getframerate(), w.getsampwidth(), w.getnchannels()) != (recordings.RATE, 2, 1):
            raise ValueError("not 8 kHz, 16 bit, mono")
        return w.readframes(w.getnframes())


def write_wav(path: Path | BinaryIO, pcm: bytes) -> None:
    with wave.open(str(path) if isinstance(path, Path) else path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(recordings.RATE)
        w.writeframes(pcm)


def new_pending(sounds_dir: Path) -> tuple[str, Path]:
    tidy(sounds_dir)
    token = secrets.token_hex(16)
    folder = pending_dir(sounds_dir) / token
    make_folders(sounds_dir, folder / "x")
    return token, folder


def expect(sounds_dir: Path, voice_id: str, name: str, default: Path | None) -> tuple[str, Path]:
    """A place for a sound of this prompt that is still to come, as ``before.wav``. ``default``
    tells how long it usually is."""
    usual = None
    if default is not None and default.suffix == ".wav":
        usual = recordings.spoken_ms(recordings.samples(read_wav(default))) or None
    token, folder = new_pending(sounds_dir)
    wanted = {"voice": voice_id, "name": name, "usual_ms": usual}
    voices.write(folder / "wanted.json", json.dumps(wanted).encode())
    return token, folder


def fill_pending(sounds_dir: Path, token: str) -> Pending:
    """``before.wav`` is there: make ``after.wav`` and say what looks wrong."""
    folder = pending_dir(sounds_dir) / token
    wanted = json.loads((folder / "wanted.json").read_text("utf-8"))
    audio = recordings.samples(read_wav(folder / "before.wav"))
    prepared = recordings.prepare(audio)
    write_wav(folder / "after.wav", recordings.to_pcm(prepared))
    reports = {
        "before": recordings.examine(audio, wanted["usual_ms"]),
        "after": recordings.examine(prepared),
    }
    about = {"voice": wanted["voice"], "name": wanted["name"]}
    about |= {version: asdict(report) for version, report in reports.items()}
    voices.write(folder / "about.json", json.dumps(about).encode())
    return pending(sounds_dir, token)[1]


def fail_pending(sounds_dir: Path, token: str, code: str) -> None:
    """The sound that came cannot be used."""
    folder = pending_dir(sounds_dir) / token
    if folder.is_dir():
        voices.write(folder / "failed.json", json.dumps(code).encode())


def _gone() -> AppError:
    return AppError(
        404, "prompts.pending_gone", "This sound is not waiting any more: upload it again"
    )


def _pending_folder(sounds_dir: Path, token: str) -> Path:
    folder = pending_dir(sounds_dir) / token
    try:
        if _TOKEN_RE.fullmatch(token) and time.time() - folder.stat().st_mtime <= PENDING_SECONDS:
            return folder
    except OSError:
        pass
    raise _gone()


def pending(sounds_dir: Path, token: str) -> tuple[Path, Pending]:
    """A sound that waits for the admin."""
    folder = _pending_folder(sounds_dir, token)
    try:
        about = json.loads((folder / "about.json").read_text("utf-8"))
        before, after = (recordings.Report(**about[v]) for v in ("before", "after"))
        return folder, Pending(token, about["voice"], about["name"], before, after)
    except (OSError, ValueError, KeyError, TypeError):
        raise _gone() from None


def arrived(sounds_dir: Path, token: str) -> Pending | str | None:
    """The sound that was expected, or the error code when it cannot be used; None: not yet."""
    folder = _pending_folder(sounds_dir, token)
    if (folder / "about.json").is_file():
        return pending(sounds_dir, token)[1]
    if (folder / "failed.json").is_file():
        return json.loads((folder / "failed.json").read_text("utf-8"))
    return None


def confirm(sounds_dir: Path, token: str, prepared: bool) -> tuple[str, str]:
    folder, sound = pending(sounds_dir, token)
    voice_id, name = sound.voice, sound.name
    replace(sounds_dir, voice_id, name, folder / ("after.wav" if prepared else "before.wav"))
    shutil.rmtree(folder, ignore_errors=True)
    return voice_id, name


def remove_pending(sounds_dir: Path, token: str) -> None:
    shutil.rmtree(pending_dir(sounds_dir) / token, ignore_errors=True)


def cancel(sounds_dir: Path, token: str) -> None:
    shutil.rmtree(_pending_folder(sounds_dir, token), ignore_errors=True)


# ---------------------------------------------------------------------- first position in a queue
ALL_BUSY = "rpbx-queue-all-busy"
BUSY = "rpbx-busy"  # an extension that is in a call
_POSITION_STARTS = ("queue-thereare", "queue-youarenext")
_PAUSE = bytes(2 * recordings.RATE * 4 // 10)  # 0.4 s


def publish_first(sounds_dir: Path, voice: voices.Voice, english_dir: Path) -> bool:
    """The folder for a caller who has not heard a position yet (rpbx.queue_voice): announcements
    of the position begin with "all agents are busy". False when the voice does not have it."""
    folder = sounds_dir / voices.FOLDER / voice.folder_name
    busy = folder / f"{ALL_BUSY}.wav"
    if not busy.is_file():
        return False
    sounds = {}
    for name in _POSITION_STARTS:
        if (own := folder / f"{name}.wav").is_file():
            sounds[name] = read_wav(own)
        elif voice.language == "en" and (ulaw := english_dir / f"{name}.ulaw").is_file():
            sounds[name] = read_wav(io.BytesIO(voices.ulaw_as_wav(ulaw.read_bytes())))
        else:
            return False
    first = folder.with_name(folder.name + voices.FIRST_SUFFIX)
    make_folders(sounds_dir, first / "x")
    for name, sound in sounds.items():
        out = io.BytesIO()
        write_wav(out, read_wav(busy) + _PAUSE + sound)
        path = first / f"{name}.wav"
        if not path.is_file() or path.read_bytes() != out.getvalue():
            voices.write(path, out.getvalue())
    return True

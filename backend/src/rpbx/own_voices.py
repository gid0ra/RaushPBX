"""Voices the admin adds, and a ZIP file that fills one.

An own voice is ``<sounds>/prompts/<id>/about.json``; its sounds are the same ``current`` and
``previous`` files as for every other voice (``rpbx.prompt_files``). It "has" every prompt of its
language, so ``voices.assemble`` takes a sentence that is not complete from another voice.

A ZIP file waits in ``.pending/<token>`` like a single sound. ``tree`` is then the complete new
folder of the voice and takes the place of the old one: all or nothing. After a power cut between
the two steps ``recover`` finishes the change.
"""

import json
import logging
import os
import re
import secrets
import shutil
import time
import wave
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from io import BytesIO
from pathlib import Path

from rpbx import prompt_files, voices
from rpbx.config import Settings
from rpbx.errors import AppError

log = logging.getLogger(__name__)

MAX_OWN = 20
MAX_ZIPS = 3
KEEP_REMOVED_SECONDS = 24 * 3600
_ID_RE = re.compile(r"own-([0-9a-f]{8})")
_FOLDER_RE = re.compile(r"[a-z]{2,3}_x[0-9a-f]{8}")
_TEXTS = {"name": 60, "source": 200, "license": 200}


# ---------------------------------------------------------------------- the voices
def _read(folder: Path, packages: Sequence[voices.Voice], settings: Settings) -> voices.Voice:
    data = json.loads((folder / "about.json").read_text("utf-8"))
    language = data["language"]
    code = _ID_RE.fullmatch(folder.name)
    listed = {p.name for p in prompt_files.listed(language)}
    if not code or not listed or data.get("gender") not in (None, "male", "female"):
        raise ValueError(folder.name)
    if not all(isinstance(data[key], str) for key in _TEXTS):
        raise ValueError(folder.name)
    same = [v for v in packages if v.folder and v.language == language]
    rules = voices.english_rules(settings) if language == "en" else None
    return voices.Voice(
        id=folder.name,
        language=language,
        names={"en": data["name"]},
        gender=data["gender"],
        code=f"x{code[1]}",
        files=frozenset(listed.union(*(v.files for v in same))),
        rules=next((v.rules for v in same if v.rules), rules),
        folder=folder,
        own=True,
        source=data["source"],
        license=data["license"],
    )


def installed(settings: Settings) -> tuple[voices.Voice, ...]:
    """All voices: English, the packages of the image and the admin's own."""
    # Without the sound storage Asterisk cannot get the files of a voice.
    if not settings.sounds_dir:
        return voices.installed("")
    packages = voices.installed(settings.voices_dir)
    root = Path(settings.sounds_dir, prompt_files.FOLDER)
    recover(Path(settings.sounds_dir))
    own = []
    for description in sorted(root.glob("own-*/about.json")):
        try:
            own.append(_read(description.parent, packages, settings))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.error("own voice left out: %s", exc)
    return (*packages, *sorted(own, key=lambda v: (v.names["en"].lower(), v.id)))


def languages() -> list[str]:
    return sorted({language for p in prompt_files.table() for language in p.texts})


def create(sounds_dir: Path, language: str, gender: str | None, texts: dict[str, str]) -> str:
    if language not in languages():
        raise AppError(422, "prompts.language_unknown", "There are no texts for this language")
    root = sounds_dir / prompt_files.FOLDER
    if len(list(root.glob("own-*"))) >= MAX_OWN:
        raise AppError(409, "prompts.too_many_voices", f"At most {MAX_OWN} own voices")
    voice_id = f"own-{secrets.token_hex(4)}"
    folder = root / voice_id
    prompt_files.make_folders(sounds_dir, folder / "about.json")
    about = {"language": language, "gender": gender, **{key: texts[key] for key in _TEXTS}}
    voices.write(folder / "about.json", json.dumps(about, ensure_ascii=False).encode())
    return voice_id


def sample(settings: Settings, voice: voices.Voice) -> bytes | None:
    """The sentence of the other voices, as callers hear it: what is missing comes from them."""
    packages = voices.installed(settings.voices_dir)
    names = next((v.sample for v in packages if v.sample and v.language == voice.language), None)
    names = names or ("queue-thereare", "digits/3", "queue-callswaiting", "queue-thankyou")
    folder = Path(settings.sounds_dir, voices.FOLDER, voice.folder_name)
    pcm = b""
    for name in names:
        english = Path(settings.voices_dir, voices.ENGLISH_FOLDER, f"{name}.ulaw")
        try:
            if (path := folder / f"{name}.wav").is_file():
                pcm += prompt_files.read_wav(path)
            elif voice.language == "en" and english.is_file():
                pcm += prompt_files.read_wav(BytesIO(voices.ulaw_as_wav(english.read_bytes())))
            else:
                return None
        except (OSError, ValueError, EOFError, wave.Error):
            return None
    out = BytesIO()
    prompt_files.write_wav(out, pcm)
    return out.getvalue()


def delete(sounds_dir: Path, voice: voices.Voice) -> None:
    """What Asterisk plays from stays for a day: a call may still be using it."""
    if not voice.own:
        raise AppError(409, "prompts.voice_not_own", "This voice is part of RaushPBX")
    folder = sounds_dir / prompt_files.FOLDER / voice.id
    aside = sounds_dir / prompt_files.FOLDER / prompt_files.PENDING / secrets.token_hex(16)
    prompt_files.make_folders(sounds_dir, aside)
    os.replace(folder, aside)  # never half a voice
    shutil.rmtree(aside, ignore_errors=True)
    published = sounds_dir / voices.FOLDER / voice.folder_name
    if published.is_dir():
        os.utime(published)


def tidy_published(sounds_dir: Path, known: Sequence[voices.Voice]) -> None:
    keep = {v.folder_name for v in known}
    for folder in (sounds_dir / voices.FOLDER).glob("*_x*"):
        old = time.time() - folder.stat().st_mtime > KEEP_REMOVED_SECONDS
        name = folder.name.removesuffix(voices.FIRST_SUFFIX)
        if old and _FOLDER_RE.fullmatch(name) and name not in keep:
            shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------- a ZIP file that waits
@dataclass
class ZipState:
    """What the panel shows; kept in ``zip.json`` of the waiting folder."""

    voice: str
    working: bool = True
    done: int = 0
    total: int = 0
    error: str | None = None
    problems: dict[str, list[str]] = field(default_factory=dict)  # every usable prompt
    unusable: dict[str, str] = field(default_factory=dict)  # {prompt: error code}
    doubled: list[str] = field(default_factory=list)
    twice: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    unknown_count: int = 0
    ignored: int = 0


def new_zip(sounds_dir: Path, voice_id: str) -> tuple[str, Path]:
    pending = sounds_dir / prompt_files.FOLDER / prompt_files.PENDING
    token, folder = prompt_files.new_pending(sounds_dir)
    if len(list(pending.glob("*/zip.json"))) >= MAX_ZIPS:
        prompt_files.remove_pending(sounds_dir, token)
        raise AppError(409, "prompts.zip_busy", "Other ZIP files are waiting: use or cancel them")
    save(folder, ZipState(voice_id))
    return token, folder


def save(folder: Path, state: ZipState) -> None:
    voices.write(folder / "zip.json", json.dumps(asdict(state), ensure_ascii=False).encode())


def load(sounds_dir: Path, token: str) -> tuple[Path, ZipState]:
    folder = sounds_dir / prompt_files.FOLDER / prompt_files.PENDING / token
    try:
        return folder, ZipState(**json.loads((folder / "zip.json").read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        raise AppError(
            404, "prompts.pending_gone", "This file is not waiting any more: upload it again"
        ) from None


def apply_zip(sounds_dir: Path, token: str, prepared: bool) -> tuple[str, int]:
    """Take over all sounds of the ZIP file in one step. Returns the voice and how many."""
    folder, state = load(sounds_dir, token)
    if state.working or state.error or not state.problems:
        raise AppError(409, "prompts.zip_not_ready", "This ZIP file has nothing to use")
    target = sounds_dir / prompt_files.FOLDER / state.voice
    if not (target / "about.json").is_file():
        raise AppError(404, "prompts.voice_not_installed", "This voice is not installed")
    tree = folder / "tree"
    shutil.rmtree(tree, ignore_errors=True)
    # Files are never changed, only replaced: links are enough and need no space.
    shutil.copytree(target, tree, copy_function=os.link)
    os.chmod(tree, voices.DIR_MODE)
    for name in state.problems:
        current, previous = (tree / v / f"{name}.wav" for v in ("current", "previous"))
        prompt_files.make_folders(tree, current, previous)
        previous.unlink(missing_ok=True)
        if current.is_file():
            os.replace(current, previous)
        source = folder / ("after" if prepared else "before") / f"{name}.wav"
        os.chmod(source, voices.FILE_MODE)
        os.link(source, current)
    os.replace(target, folder / "old")
    recover(sounds_dir)
    shutil.rmtree(folder, ignore_errors=True)
    return state.voice, len(state.problems)


def recover(sounds_dir: Path) -> None:
    """Finish a change that was stopped between its two steps."""
    root = sounds_dir / prompt_files.FOLDER
    for old in root.glob(f"{prompt_files.PENDING}/*/old"):
        try:
            voice_id = json.loads((old.parent / "zip.json").read_text("utf-8"))["voice"]
            if _ID_RE.fullmatch(voice_id) and not (root / voice_id).exists():
                os.replace(old.parent / "tree", root / voice_id)
        except (OSError, ValueError, KeyError):
            continue  # somebody else was faster

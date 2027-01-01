"""Voices of the system prompts: which are installed, which one is chosen, and its files.

A voice is a package: ``voice.json`` (in Git, ``backend/voices``) and its audio, which is not in
Git and is put into the image by ``python -m rpbx.voices``. A package without its audio is not
installed: it is not shown and cannot be chosen. A new package needs no change here.

What Asterisk plays is a folder made from the chosen package, ``<sounds>/voices/<language>_<code>``,
and the language code of a call is the path to it. Asterisk looks for each file on its own and
takes English when it is missing, so one sentence could change its voice in the middle. That is
why the folder is made sentence by sentence: a sentence comes completely from the chosen package,
else completely from another one of the same language, else it is left out and is English. The
sentences that are put together from pieces share pieces (the numbers), so they go together.
"""

import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import wave
import zipfile
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.config import Settings
from rpbx.models import AppSetting

log = logging.getLogger(__name__)

VOICE_KEY = "prompts.voice"
HINT_KEY = "prompts.hint_answered"
ENGLISH = "asterisk-en"
FOLDER = "voices"
# Language codes of a caller in a queue: the position has rules of its own (ordinals); the first
# time "all agents are busy" comes before it (rpbx.queue_voice). Both have 6 characters, which the
# dialplan cuts off.
QUEUE_SUFFIX = "_queue"
FIRST_SUFFIX = "_first"
# The English prompts as Asterisk has them, to listen to in the panel (put into the image).
ENGLISH_FOLDER = "asterisk-en"
# Asterisk writes it when it starts, from the prompts callers hear (asterisk/entrypoint.sh).
ENGLISH_SAMPLE = Path("samples", "en.ulaw")
MAX_SAMPLE_BYTES = 1_000_000
FILE_MODE, DIR_MODE = 0o640, 0o2750
_STAMP = ".made-from"

_ID_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_LANGUAGE_RE = re.compile(r"[a-z]{2,3}")
# Short (Asterisk allows 39 characters for the whole language code) and without "_", where
# Asterisk cuts the code.
_CODE_RE = re.compile(r"[a-z0-9-]{1,12}")
_FILE_RE = re.compile(r"(digits/)?[A-Za-z0-9][A-Za-z0-9-]{0,60}")
_RULE_RE = re.compile(r"_[A-Za-z0-9\[\]\-:.']+ => \S.*")

# Pieces of sentences that Asterisk puts together. Every other prompt is a sentence of its own.
PIECES = frozenset(
    """
    queue-thereare queue-callswaiting vm-theperson vm-isunavail vm-isonphone vm-youhave vm-no vm-and
    vm-INBOX vm-Old vm-Work vm-Family vm-Friends vm-Urgent vm-message vm-messages vm-press vm-for
    vm-savedto vm-onefor vm-onefor-full vm-received vm-duration vm-minutes vm-from-phonenumber
    """.split()  # noqa: SIM905
)


def is_piece(name: str) -> bool:
    return name.startswith("digits/") or name in PIECES


@dataclass(frozen=True)
class Rules:
    """Lines for Asterisk's say.conf: for everything, and for the position in a queue."""

    base: tuple[str, ...]
    queue: tuple[str, ...] = ()


@dataclass(frozen=True)
class Voice:
    id: str
    language: str
    names: dict[str, str]
    gender: str | None = None
    preselected: bool = False
    code: str = ""
    sample: tuple[str, ...] = ()
    files: frozenset[str] = frozenset()
    rules: Rules | None = None
    folder: Path | None = None  # None: the English prompts inside Asterisk
    computer: bool = False  # made by a computer; the panel says so
    own: bool = False  # added by the admin (rpbx.own_voices)
    source: str = ""
    license: str = ""

    @property
    def channel_language(self) -> str:
        """The language code of a call: the folder Asterisk plays from."""
        return f"rpbx/{FOLDER}/{self.folder_name}" if self.folder else self.language

    @property
    def folder_name(self) -> str:
        return f"{self.language}_{self.code}"

    def path(self, name: str) -> Path:
        if self.folder is None:
            raise ValueError(f"{self.id} is inside Asterisk")
        return self.folder / "sounds" / f"{name}.wav"

    def has(self, names: Iterable[str]) -> bool:
        return all(n in self.files and self.path(n).is_file() for n in names)


ENGLISH_VOICE = Voice(
    ENGLISH, "en", {"en": "Standard voice", "fa": "صدای استاندارد"}, preselected=True
)


@dataclass(frozen=True)
class Say:
    """What the generated say_rpbx.conf needs: (section, lines) in order. Empty = built in."""

    sections: tuple[tuple[str, tuple[str, ...]], ...] = ()


# ---------------------------------------------------------------------- packages
def read_rules(path: Path) -> Rules:
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line in ("[base]", "[queue]"):
            current = sections.setdefault(line[1:-1], [])
        elif current is None or not _RULE_RE.fullmatch(line):
            raise ValueError(f"{path.name}: unexpected line {line!r}")
        else:
            current.append(line)
    if not sections.get("base"):
        raise ValueError(f"{path.name}: [base] is missing")
    return Rules(tuple(sections["base"]), tuple(sections.get("queue", ())))


def read_package(folder: Path) -> Voice:
    """A package from its description. ValueError when it does not make sense."""
    data = json.loads((folder / "voice.json").read_text(encoding="utf-8"))
    names, files, sample = data["names"], data["files"], data["sample"]
    checks = {
        "id": _ID_RE.fullmatch(data["id"]) and data["id"] == folder.name,
        "language": _LANGUAGE_RE.fullmatch(data["language"]),
        "code": _CODE_RE.fullmatch(data["code"]),
        "names": isinstance(names, dict) and all(isinstance(v, str) and v for v in names.values())
        and "en" in names,
        "gender": data.get("gender") in (None, "male", "female"),
        "files": bool(files) and all(_FILE_RE.fullmatch(f) for f in files),
        "sample": bool(sample) and set(sample) <= set(files),
        "rules": _LANGUAGE_RE.fullmatch(data["rules"]),
    }  # fmt: skip
    wrong = [key for key, ok in checks.items() if not ok]
    if wrong:
        raise ValueError(f"{folder.name}: wrong {', '.join(wrong)}")
    return Voice(
        id=data["id"],
        language=data["language"],
        names=names,
        gender=data.get("gender"),
        preselected=data.get("preselected") is True,
        computer=data.get("computer") is True,
        code=data["code"],
        sample=tuple(sample),
        files=frozenset(files),
        rules=read_rules(folder.parent / "rules" / f"{data['rules']}.conf"),
        folder=folder,
    )


@lru_cache(maxsize=4)
def installed(directory: str) -> tuple[Voice, ...]:
    """English, which is part of Asterisk, and every package with its audio. They are part of the
    image, so they are read once."""
    found = [ENGLISH_VOICE]
    if directory and Path(directory).is_dir():
        for description in sorted(Path(directory).glob("*/voice.json")):
            if not (description.parent / "sounds").is_dir():
                continue
            try:
                voice = read_package(description.parent)
                if any(v.folder_name == voice.folder_name for v in found if v.folder):
                    raise ValueError(f"{voice.id}: {voice.folder_name} is used already")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                log.error("voice package left out: %s", exc)
                continue
            if voice.has(voice.sample):
                found.append(voice)
            else:
                log.error("voice package %s left out: its sample is not complete", voice.id)
    return tuple(found)


def english_rules(settings: Settings) -> Rules | None:
    path = Path(settings.voices_dir, "rules", "en.conf")
    return read_rules(path) if path.is_file() else None


def find(voices: Sequence[Voice], voice_id: str) -> Voice | None:
    return next((v for v in voices if v.id == voice_id), None)


async def chosen(db: AsyncSession, voices: Sequence[Voice]) -> Voice:
    """The voice of the settings; English when none was chosen, as before voices existed, or when
    the chosen one is not installed (any more)."""
    value = await db.scalar(select(AppSetting.value).where(AppSetting.key == VOICE_KEY))
    if not isinstance(value, str):
        return ENGLISH_VOICE
    voice = find(voices, value)
    if voice is None:
        log.warning("voice %s is not installed: prompts are English", value)
    return voice or ENGLISH_VOICE


# ---------------------------------------------------------------------- the folder for Asterisk
def english_with(own: Mapping[str, Path], folder: Path) -> Voice:
    """English for calls when the admin has replaced prompts: a folder with only these. Asterisk
    takes everything else from its own prompts, and its built-in rules for numbers fit both."""
    return replace(ENGLISH_VOICE, code="own", files=frozenset(own), folder=folder)


def own_pieces_missing(
    voice: Voice, own: Collection[str], listed: Collection[str]
) -> tuple[frozenset[str], frozenset[str]]:
    """(pieces, those of them without an own file). ``listed``: the prompts with words to say."""
    known = frozenset(listed) or voice.files
    pieces = frozenset(n for n in known if is_piece(n))
    return pieces, pieces - frozenset(own)


def _sources(voice: Voice, voices: Sequence[Voice]) -> list[Voice]:
    """Where its sentences come from: the voice itself, then others of its language."""
    others = (v for v in voices if v.folder and v.language == voice.language and v.id != voice.id)
    return [voice, *others]


def silent(
    voice: Voice, voices: Sequence[Voice], own: Collection[str], sentences: Collection[str]
) -> list[str]:
    """Which of these whole sentences a caller does not hear in ``voice``: no sound is there, as
    ``assemble`` finds them. English always has something to say (the prompts of Asterisk)."""
    if voice.language == "en":
        return []
    sources = _sources(voice, voices)
    return [
        name
        for name in sentences
        if name not in own
        and not (name in voice.files and any(source.has([name]) for source in sources))
    ]


def assemble(
    voice: Voice,
    voices: Sequence[Voice],
    own: Mapping[str, Path] | None = None,
    listed: Collection[str] = (),
) -> dict[str, Path]:
    """{prompt: file} for the folder of ``voice``, sentence by sentence (see above). ``own``: the
    admin's files. They are another speaker, so pieces of sentences wait until all are there."""
    own = own or {}
    sources = _sources(voice, voices)
    pieces = {f for f in voice.files if is_piece(f)}
    out: dict[str, Path] = {}
    needed, missing = own_pieces_missing(voice, own, listed)
    if needed and not missing:
        out.update({name: own[name] for name in needed})
        # Not words, such as the short silence for "messages" in Persian.
        for name in pieces - needed:
            if source := next((v for v in sources if v.has([name])), None):
                out[name] = source.path(name)
        pieces = set()
    whole = {f for f in {*voice.files, *own} if not is_piece(f)}
    out.update({name: own[name] for name in whole & set(own)})
    for sentence in (pieces, *({f} for f in sorted(whole - set(own)))):
        source = next((v for v in sources if v.has(sentence)), None)
        if source is None:
            if voice.language != "en":
                log.warning("voice %s: %s prompts are not complete, English instead", voice.id,
                            len(sentence))  # fmt: skip
            continue
        out.update({name: source.path(name) for name in sentence})
    return out


def publish(
    voice: Voice,
    voices: Sequence[Voice],
    sounds_dir: Path,
    own: Mapping[str, Path] | None = None,
    listed: Collection[str] = (),
) -> bool:
    """Bring the folder of ``voice`` up to date. Returns whether its numbers are there, so that
    its own rules can be used. Folders of other voices stay: a call may still be using them."""
    plan = assemble(voice, voices, own, listed)
    numbers = any(is_piece(name) for name in plan)
    folder = sounds_dir / FOLDER / voice.folder_name
    stamp = hashlib.sha256()
    for name, source in sorted(plan.items()):
        stat = source.stat()
        stamp.update(f"{name}|{source}|{stat.st_size}|{stat.st_mtime_ns}\n".encode())
    made_from = folder / _STAMP
    if (
        made_from.is_file()
        and made_from.read_text() == stamp.hexdigest()
        and all((folder / f"{name}.wav").is_file() for name in plan)
    ):
        return numbers
    for sub in (sounds_dir / FOLDER, folder, folder / "digits"):
        sub.mkdir(exist_ok=True)
        os.chmod(sub, DIR_MODE)
    made_from.unlink(missing_ok=True)
    wanted = {folder / f"{name}.wav" for name in plan}
    for old in folder.rglob("*"):
        if old.is_file() and old not in wanted:
            old.unlink()
    for name, source in plan.items():
        write(folder / f"{name}.wav", source.read_bytes())
    write(made_from, stamp.hexdigest().encode())
    return numbers


def write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, FILE_MODE)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def say_rules(voices: Sequence[Voice], numbers: set[str], english: Rules | None) -> Say:
    """Rules for the voices whose numbers are in place (``numbers``: their ids)."""
    sections: list[tuple[str, tuple[str, ...]]] = []
    for voice in voices:
        if voice.id in numbers and voice.rules:
            sections.append((voice.channel_language, voice.rules.base))
            # Asterisk cuts "<code>_queue" at the first "_" and would not find the section above:
            # sections of their own, with everything. The first rule that fits is used.
            queue = voice.rules.queue + voice.rules.base
            sections.append((voice.channel_language + QUEUE_SUFFIX, queue))
            sections.append((voice.channel_language + FIRST_SUFFIX, queue))
    if sections and english:
        sections.insert(0, ("en", english.base))
    return Say(tuple(sections))


# ---------------------------------------------------------------------- the sample
def _ulaw_decode(code: int) -> int:
    code = ~code & 0xFF
    value = (((code & 0x0F) << 3) + 0x84) << ((code & 0x70) >> 4)
    return 0x84 - value if code & 0x80 else value - 0x84


def _ulaw_encode(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    value = min(abs(sample), 32635) + 0x84
    exponent = value.bit_length() - 8
    return ~(sign | exponent << 4 | (value >> (exponent + 3)) & 0x0F) & 0xFF


def ulaw_as_wav(ulaw: bytes) -> bytes:
    table = [_ulaw_decode(i).to_bytes(2, "little", signed=True) for i in range(256)]
    out = BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(table[b] for b in ulaw))
    return out.getvalue()


@lru_cache(maxsize=32)
def _package_sample(voice_files: tuple[Path, ...]) -> bytes:
    ulaw = bytearray()
    for path in voice_files:
        with wave.open(str(path), "rb") as w:
            if (w.getframerate(), w.getsampwidth(), w.getnchannels()) != (8000, 2, 1):
                raise ValueError(f"{path.name} is not 8 kHz, 16 bit, mono")
            data = w.readframes(w.getnframes())
        ulaw += bytes(
            _ulaw_encode(int.from_bytes(data[i : i + 2], "little", signed=True))
            for i in range(0, len(data) - 1, 2)
        )
    return ulaw_as_wav(bytes(ulaw))


def sample(voice: Voice, recordings_dir: str) -> bytes | None:
    """One sentence as a caller hears it (G.711), as a WAV file for the browser. None when it is
    not there: the English one comes from Asterisk, which may never have started."""
    if voice.folder:
        return _package_sample(tuple(voice.path(name) for name in voice.sample))
    path = Path(recordings_dir, ENGLISH_SAMPLE)
    try:
        # Asterisk's container writes here too: no links, no waiting for a pipe, and
        # not more than a sentence.
        flags = (getattr(os, n, 0) for n in ("O_NOFOLLOW", "O_NONBLOCK", "O_BINARY"))
        fd = os.open(path, sum(flags, os.O_RDONLY))
        with os.fdopen(fd, "rb") as fh:
            data = fh.read(MAX_SAMPLE_BYTES)
    except OSError:
        return None
    return ulaw_as_wav(data) if recordings_dir and data else None


# ---------------------------------------------------------------------- building the image
def copy_english(source: Path, target: Path) -> int:
    """Take the prompts of the list from Asterisk's package of English sounds (.ulaw). A prompt
    without words of its own there (RaushPBX's) is left out. Returns how many."""
    from rpbx.prompt_files import listed

    found = [p.name for p in listed("en") if (source / f"{p.name}.ulaw").is_file()]
    for name in found:
        path = target / ENGLISH_FOLDER / f"{name}.ulaw"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((source / f"{name}.ulaw").read_bytes())
    for pattern in ("LICENSE-*", "CREDITS-*"):
        for text in source.glob(pattern):
            (target / ENGLISH_FOLDER / text.name).write_bytes(text.read_bytes())
    return len(found)


def unpack(source: Path, target: Path) -> list[str]:
    """Copy descriptions and rules from ``source`` to ``target``, with the audio of every package
    whose archive ``<id>.zip`` is there. Returns the ids of the packages with audio."""
    done = []
    (target / "rules").mkdir(parents=True, exist_ok=True)
    for rules in sorted((source / "rules").glob("*.conf")):
        read_rules(rules)
        (target / "rules" / rules.name).write_bytes(rules.read_bytes())
    for description in sorted(source.glob("*/voice.json")):
        voice = read_package(description.parent)
        out = target / voice.id
        out.mkdir(exist_ok=True)
        (out / "voice.json").write_bytes(description.read_bytes())
        archive = source / f"{voice.id}.zip"
        if not archive.is_file():
            continue
        data = archive.read_bytes()
        expected = json.loads(description.read_text(encoding="utf-8"))["archive_sha256"]
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"{archive.name}: wrong checksum")
        with zipfile.ZipFile(BytesIO(data)) as z:
            for name in sorted(voice.files):
                path = out / "sounds" / f"{name}.wav"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(z.read(f"{voice.id}/sounds/{name}.wav"))
            for info in z.infolist():
                folder, _, name = info.filename.rpartition("/")
                if folder == f"{voice.id}/licenses" and re.fullmatch(r"[\w.-]+", name):
                    (out / "licenses").mkdir(exist_ok=True)
                    (out / "licenses" / name).write_bytes(z.read(info))
        done.append(voice.id)
    return done


if __name__ == "__main__":
    print("voices with audio:", ", ".join(unpack(Path(sys.argv[1]), Path(sys.argv[2]))) or "none")
    if len(sys.argv) > 3:
        print("English prompts to listen to:", copy_english(Path(sys.argv[3]), Path(sys.argv[2])))

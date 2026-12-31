"""Read a ZIP file with sounds for the system prompts.

Nothing in it is trusted. A name is only compared with the list of prompts and never used as a
path, and bytes are counted while they are unpacked: the sizes in the ZIP file can be wrong.
"""

import re
import stat
import struct
import zipfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from rpbx.errors import AppError
from rpbx.prompt_files import Prompt

MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_FILES = 3000
MAX_DIRECTORY_BYTES = 1024 * 1024
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 300 * 1024 * 1024
# Silence packs very well, so the ratio counts only for the whole file and from this size on.
MAX_RATIO, RATIO_FROM_BYTES = 100, 20 * 1024 * 1024

# Best first: a set often has the same prompt in several formats.
ENDINGS = ("wav", "flac", "ulaw", "ul", "pcm", "alaw", "al", "g722", "m4a", "ogg", "mp3", "gsm")
# Folder names of languages that other systems use.
_LANGUAGES = {"pr": "fa"}
_NUMBER_RE = re.compile(r"\d{3,4}")
_LANGUAGE_RE = re.compile(r"[a-z]{2}")
_END = b"PK\x05\x06"
_END_BYTES = 22


@dataclass(frozen=True)
class Found:
    """A file of the ZIP that belongs to a prompt."""

    info: zipfile.ZipInfo
    ending: str
    doubled: bool = False  # a name such as "vm-goodbye.gsm.wav"


@dataclass
class Contents:
    known: dict[str, Found] = field(default_factory=dict)
    unknown: list[str] = field(default_factory=list)  # audio files of no prompt in the list
    twice: list[str] = field(default_factory=list)  # prompts with two files: none is used
    ignored: int = 0  # not audio


def _refuse(reason: str) -> AppError:
    return AppError(422, "prompts.zip_refused", f"This ZIP file cannot be used: {reason}")


def _check_directory(path: Path) -> None:
    """Before ``zipfile`` reads the whole list of files into memory."""
    size = path.stat().st_size
    if size > MAX_ZIP_BYTES:
        raise AppError(413, "prompts.zip_too_large", "The ZIP file is larger than 100 MB")
    with path.open("rb") as f:
        start = max(size - _END_BYTES - 0xFFFF - 20, 0)
        f.seek(start)
        tail = f.read()
    # The same place where ``zipfile`` looks.
    at = len(tail) - _END_BYTES
    if at < 0 or tail[at : at + 4] != _END or tail[-2:] != b"\0\0":
        at = tail.rfind(_END)
    if at < 0 or len(tail) - at < _END_BYTES:
        raise _refuse("it is damaged or not a ZIP file")
    if tail[max(at - 20, 0) : at].startswith(b"PK\x06\x07"):
        raise _refuse("it is too large")
    count, length = struct.unpack("<HL", tail[at + 10 : at + 16])
    if count > MAX_FILES or length > MAX_DIRECTORY_BYTES:
        raise _refuse(f"it has more than {MAX_FILES} files")


def _check_entry(info: zipfile.ZipInfo) -> None:
    name = info.orig_filename
    if (
        "\\" in name
        or "\0" in name
        or name.startswith("/")
        or re.match(r"[A-Za-z]:", name)
        or ".." in name.split("/")
    ):
        raise _refuse("it has a file name that points to another folder")
    mode = info.external_attr >> 16
    if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise _refuse("it has a link or a special file")
    if info.flag_bits & 0x1:
        raise _refuse("it is protected with a password")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise _refuse("it is packed in a way that is not supported")
    if name.lower().endswith(".zip"):
        raise _refuse("it has another ZIP file inside")


def open_zip(path: Path) -> zipfile.ZipFile:
    """The ZIP file, after everything that can be seen without unpacking was checked."""
    _check_directory(path)
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, ValueError, struct.error, NotImplementedError, OSError):
        raise _refuse("it is damaged or not a ZIP file") from None
    try:
        if len(archive.infolist()) > MAX_FILES:
            raise _refuse(f"it has more than {MAX_FILES} files")
        for info in archive.infolist():
            _check_entry(info)
    except BaseException:
        archive.close()
        raise
    return archive


def _split(file: str) -> tuple[str, str, bool]:
    """(name, ending, doubled). The ending is empty for what is not audio."""
    stem, dot, ending = file.rpartition(".")
    if not dot or ending.lower() not in ENDINGS:
        return file, "", False
    inner, dot, second = stem.rpartition(".")
    if dot and second.lower() in ENDINGS:
        return inner, ending.lower(), True
    return stem, ending.lower(), False


def match(archive: zipfile.ZipFile, language: str, listed: Sequence[Prompt]) -> Contents:
    """Which file is which prompt: by its name in Asterisk or its row of the recording sheet."""
    names = {p.name.lower(): p.name for p in listed}
    rows = {p.no: p.name for p in listed}
    out = Contents()
    found: dict[str, list[tuple[tuple, Found]]] = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        *folders, file = info.filename.split("/")
        stem, ending, doubled = _split(file)
        if not ending or file.startswith(".") or "__MACOSX" in folders:
            out.ignored += 1
            continue
        languages = [_LANGUAGES.get(f, f) for f in map(str.lower, folders)
                     if _LANGUAGE_RE.fullmatch(f)]  # fmt: skip
        in_digits = bool(folders) and folders[-1].lower() == "digits"
        name = names.get(f"digits/{stem}".lower() if in_digits else stem.lower())
        if name is None and not in_digits and _NUMBER_RE.fullmatch(stem):
            name = rows.get(int(stem))
        if name is None or (languages and languages[-1] != language):
            out.unknown.append(info.filename)
            continue
        rank = (doubled, ENDINGS.index(ending))
        found.setdefault(name, []).append((rank, Found(info, ending, doubled)))
    for name, files in found.items():
        files.sort(key=lambda f: f[0])
        if len(files) > 1 and files[0][0] == files[1][0]:
            out.twice.append(name)
        else:
            out.known[name] = files[0][1]
    return out


class Unpacker:
    """Unpacks files of one ZIP file and keeps count of all bytes that came out."""

    def __init__(self, archive: zipfile.ZipFile) -> None:
        self._archive = archive
        self._packed = max(Path(archive.filename or "").stat().st_size, 1)
        self.total = 0

    def read(self, info: zipfile.ZipInfo) -> bytes | None:
        """The bytes, or None for a file that is damaged or too large."""
        out = bytearray()
        try:
            with self._archive.open(info) as source:
                while chunk := source.read(64 * 1024):
                    out += chunk
                    self.total += len(chunk)
                    if self.total > MAX_TOTAL_BYTES or (
                        self.total > RATIO_FROM_BYTES and self.total > MAX_RATIO * self._packed
                    ):
                        raise _refuse("it is too large when it is unpacked")
                    if len(out) > MAX_FILE_BYTES:
                        return None
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, OSError):
            return None
        return bytes(out)

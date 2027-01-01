"""Recordings of calls: from the files of Asterisk to one recording per call.

Asterisk records each channel in a file of its own while two people talk ([rpbx-rec-...] in the
generated dialplan). Below ``calls`` in the recordings directory:

  on       Asterisk begins a new file only while this one is fresh: renewed here when there is room
  live/    being written; a file moves to done/ when it is complete
  done/    complete, and empty ".never" files that say who is the reason for silence
  store/   only for the API: .in/ (taken from Asterisk), .work/ and the finished recordings,
           <yyyymm>/<call>/mix.ogg and side-<n>.ogg, one for each channel

When no channel of a call is left, its parts are put on one time line and compressed, at the lowest
priority in processes of their own. The result is decoded again to check its length; only then are
the files of Asterisk deleted. Every step can be repeated after a power cut. A file that is still in
live/ although its channel is gone was cut off: the recording is kept and marked as incomplete.

Nothing here can stop a call: without room, or without this program, Asterisk just records nothing.
"""

import asyncio
import contextlib
import errno
import logging
import math
import os
import re
import shutil
import stat
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx.asterisk.ami import AmiError
from rpbx.call_records import retention_days
from rpbx.call_settings import RECORDING_KEY
from rpbx.errors import AppError
from rpbx.models import AppSetting, CallRecording

log = logging.getLogger(__name__)

RATE = 16_000
BYTES_PER_MS = RATE * 2 // 1000
BITRATE = "24k"
RESERVE = 3 << 30  # bytes that stay free for the database, voicemail and backups
GIB = 1 << 30
WARN_AT = 0.8  # of the limit
RENEW_SECONDS = 60  # Asterisk believes the sign for 15 minutes (RenderedCallRecording.fresh)
CUT_SECONDS = 60  # a file without its channel that was not written for so long
SETTLE_SECONDS = 3
KEEP_DAYS, KEEP_DAYS_MAX = 90, 3650
MAX_GB, MAX_GB_MAX = 20, 100_000
AUDIO = ("ready", "incomplete")  # the states with files

_NAME = re.compile(
    r"(?P<ms>[0-9]{13})_(?P<linked>[0-9]{1,12}\.[0-9]{1,12})_(?P<own>[0-9]{1,12}\.[0-9]{1,12})_"
    r"(?P<other>[0-9]{1,12}\.[0-9]{1,12})?_(?P<who>[-0-9a-z_]{1,40})"
    r"(?P<cut>\.cut)?\.(?P<kind>sln16|never)"
)
_FOLDER = re.compile(r"[0-9]{6}/[0-9]{1,12}\.[0-9]{1,12}-[0-9]{13}")

Level = Literal["ok", "near", "limit", "disk", "unavailable"]


# ---------------------------------------------------------------------------- settings
@dataclass(frozen=True)
class RecordingSettings:
    all: bool = False  # the main switch
    keep_days: int = KEEP_DAYS
    max_gb: int = MAX_GB


async def load_settings(db: AsyncSession) -> RecordingSettings:
    row = await db.get(AppSetting, RECORDING_KEY)
    value = row.value if row and isinstance(row.value, dict) else {}

    def number(key: str, default: int) -> int:
        found = value.get(key)
        return found if type(found) is int and found > 0 else default

    return RecordingSettings(
        value.get("all") is True, number("keep_days", KEEP_DAYS), number("max_gb", MAX_GB)
    )


async def store_settings(db: AsyncSession, new: RecordingSettings) -> None:
    if not 1 <= new.keep_days <= KEEP_DAYS_MAX:
        raise AppError(422, "recording.invalid_keep_days", f"Keep 1 to {KEEP_DAYS_MAX} days")
    if not 1 <= new.max_gb <= MAX_GB_MAX:
        raise AppError(422, "recording.invalid_max_gb", f"Limit: 1 to {MAX_GB_MAX} GB")
    value = {"all": new.all, "keep_days": new.keep_days, "max_gb": new.max_gb}
    row = await db.get(AppSetting, RECORDING_KEY)
    if row is None:
        db.add(AppSetting(key=RECORDING_KEY, value=value))
    else:
        row.value = value


# ---------------------------------------------------------------------------- files
@contextlib.contextmanager
def _directory(path: Path) -> Iterator[int]:
    """A directory that the API made, never a link: checked and used through one descriptor."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(fd).st_uid != os.geteuid():
            raise PermissionError(errno.EPERM, "not made by the API", str(path))
        yield fd
    finally:
        os.close(fd)


class Folders:
    def __init__(self, recordings_dir: str | Path) -> None:
        self.calls = Path(recordings_dir) / "calls"
        self.sign = self.calls / "on"
        self.live = self.calls / "live"
        self.done = self.calls / "done"
        self.store = self.calls / "store"
        self.taken = self.store / ".in"
        self.work = self.store / ".work"

    def prepare(self) -> None:
        """Asterisk writes through the group into ``live`` and ``done`` only; the rest is ours."""
        # It can also write in the directory above, for the recordings of *77: with the sticky bit
        # it cannot rename or remove what is ours there.
        with contextlib.suppress(PermissionError), _directory(self.calls.parent) as fd:
            mode = stat.S_IMODE(os.fstat(fd).st_mode)
            if not mode & stat.S_ISVTX:
                os.fchmod(fd, mode | stat.S_ISVTX)
        for path, mode in (
            (self.calls, 0o2750), (self.live, 0o2770), (self.done, 0o2770),
            (self.store, 0o700), (self.taken, 0o700), (self.work, 0o700),
        ):  # fmt: skip
            with contextlib.suppress(FileExistsError):
                path.mkdir()
            with _directory(path) as fd:
                if stat.S_IMODE(os.fstat(fd).st_mode) != mode:
                    os.fchmod(fd, mode)

    def files(self, folder: str) -> Path:
        """The directory of a finished recording."""
        if not _FOLDER.fullmatch(folder):
            raise ValueError("not a recording")
        return self.checked_store() / folder

    def checked_store(self) -> Path:
        """The directory of all finished recordings, or an error when it is not the API's own."""
        for path in (self.calls, self.store):
            with _directory(path):
                pass
        return self.store


@dataclass(frozen=True)
class Part:
    """One file of Asterisk: what one channel said during one connection, or a ".never"."""

    path: Path
    ms: int
    linked: str
    own: str
    other: str
    who: str
    never: bool
    cut: bool
    bytes: int = 0

    @property
    def duration(self) -> int:
        return self.bytes // BYTES_PER_MS

    @property
    def ids(self) -> set[str]:
        return {i for i in (self.linked, self.own, self.other) if i}


def parse(path: Path) -> Part | None:
    m = _NAME.fullmatch(path.name)
    if m is None:
        return None
    return Part(
        path, int(m["ms"]), m["linked"], m["own"], m["other"] or "", m["who"],
        m["kind"] == "never", bool(m["cut"]), path.lstat().st_size,
    )  # fmt: skip


def _list(folder: Path) -> list[Path]:
    with contextlib.suppress(OSError):
        return sorted(folder.iterdir())
    return []


def take(folders: Folders, live_ids: set[str], now: float) -> None:
    """Move what Asterisk has finished (or left behind) where only the API can write."""

    def move(path: Path, name: str) -> None:
        # Asterisk owns these files: never follow a link, and look again after the move.
        target = folders.taken / name
        path.rename(target)
        if not stat.S_ISREG(target.lstat().st_mode):
            log.warning("call recordings: %s is not a file, removed", name)
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink()

    for path in _list(folders.done):
        if _NAME.fullmatch(path.name):
            move(path, path.name)
    for path in _list(folders.live):
        part = parse(path)
        if part is None or part.never or part.cut or part.own in live_ids:
            continue
        if now - path.lstat().st_mtime > CUT_SECONDS:
            move(path, f"{path.stem}.cut.sln16")


def group(parts: Iterable[Part]) -> list[list[Part]]:
    """The parts of each call, in order. Parts belong together when they share a channel: the call
    to the other phone that comes before an attended transfer is part of the call."""
    calls: list[tuple[set[str], list[Part]]] = []
    for part in parts:
        ids, members = part.ids, [part]
        rest = []
        for known in calls:
            if known[0] & ids:
                ids |= known[0]
                members += known[1]
            else:
                rest.append(known)
        calls = [*rest, (ids, members)]
    return [sorted(members, key=lambda p: (p.ms, p.path.name)) for _, members in calls]


def _order(call_id: str) -> tuple[int, int]:
    seconds, _, count = call_id.partition(".")
    return int(seconds), int(count)


@dataclass
class Plan:
    """What becomes of the parts of one call."""

    start: int  # ms since 1970
    duration: int
    ids: list[str]  # oldest first
    parts: list[dict[str, Any]]
    sides: list[tuple[str, list[Part]]] = field(default_factory=list)  # (who, files in order)
    cut: bool = False

    @property
    def folder(self) -> str:
        month = datetime.fromtimestamp(self.start / 1000, UTC).strftime("%Y%m")
        return f"{month}/{self.ids[0]}-{self.start}"


def plan(call: list[Part]) -> Plan | None:
    """None: nothing to keep."""
    audio = [p for p in call if not p.never and p.duration > 0]
    silent = [p for p in call if p.never]
    if not audio and not silent:
        return None
    start = min(p.ms for p in (*audio, *silent))
    end = max([p.ms + p.duration for p in audio], default=start)
    talks: dict[tuple[int, frozenset[str]], dict[str, Any]] = {}
    for p in audio:  # the two files of a connection have the same time
        talk = talks.setdefault(
            (p.ms, frozenset((p.own, p.other))), {"at": p.ms - start, "ms": 0, "who": []}
        )
        talk["ms"] = max(talk["ms"], p.duration)
        talk["who"].append(p.who)
    parts = [*talks.values(), *({"at": p.ms - start, "never": p.who} for p in silent)]
    channels: dict[str, list[Part]] = {}
    for p in audio:
        channels.setdefault(p.own, []).append(p)
    return Plan(
        start=start,
        duration=end - start,
        ids=sorted(set().union(*(p.ids for p in call)), key=_order),
        parts=sorted(parts, key=lambda x: x["at"]),
        sides=[(files[0].who, files) for files in channels.values()],
        cut=any(p.cut for p in call),
    )


# ---------------------------------------------------------------------------- compression
def _low_priority() -> list[str]:
    found = []
    if shutil.which("nice"):
        found += ["nice", "-n", "19"]
    if shutil.which("ionice"):
        found += ["ionice", "-c", "3"]
    return found


def ffmpeg_args(ffmpeg: str, todo: Plan, work: Path) -> list[str]:
    """One file for each channel with silence where it was not recorded, and all of them mixed."""
    args = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-filter_threads", "1"]
    raw = ["-protocol_whitelist", "file", "-f", "s16le", "-ar", str(RATE), "-ac", "1"]
    graph, count, mixed = [], 0, []
    for n, (_, files) in enumerate(todo.sides, 1):
        at, pieces = todo.start, []
        for part in files:
            if part.ms > at:
                graph.append(
                    f"anullsrc=r={RATE}:cl=mono,atrim=duration={(part.ms - at) / 1000:.3f},"
                    f"aformat=sample_fmts=s16[g{count}]"
                )
                pieces.append(f"[g{count}]")
            args += [*raw, "-i", str(part.path)]
            graph.append(f"[{count}:a]aformat=sample_fmts=s16[p{count}]")
            pieces.append(f"[p{count}]")
            at = max(at, part.ms) + part.duration
            count += 1
        graph.append(f"{''.join(pieces)}concat=n={len(pieces)}:v=0:a=1,asplit[s{n}][m{n}]")
        mixed.append(f"[m{n}]")
    graph.append(
        f"{''.join(mixed)}amix=inputs={len(mixed)}:duration=longest:normalize=0,"
        "alimiter=limit=0.95:level=0[mix]"
    )
    args += ["-filter_complex", ";".join(graph)]
    names = [("mix", "mix.ogg"), *((f"s{n}", f"side-{n}.ogg") for n in range(1, len(mixed) + 1))]
    for label, name in names:
        args += [
            "-map", f"[{label}]", "-map_metadata", "-1", "-c:a", "libopus", "-b:a", BITRATE,
            "-application", "voip", "-ar", str(RATE), "-ac", "1", "-threads", "1", "-f", "ogg",
            str(work / name),
        ]  # fmt: skip
    return args


class CompressError(Exception):
    pass


async def _run(args: list[str], seconds: float, sink: Callable[[bytes], None] | None = None) -> int:
    """Run to the end; ``sink`` gets what the program writes. Returns the number of these bytes."""
    proc = await asyncio.create_subprocess_exec(
        *_low_priority(),
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if sink else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )

    async def size() -> int:
        total = 0
        while proc.stdout and (data := await proc.stdout.read(1 << 16)):
            total += len(data)
            sink(data)
        return total

    try:
        async with asyncio.timeout(seconds):
            total, err = await asyncio.gather(size(), proc.stderr.read())
            await proc.wait()
    except TimeoutError:
        raise CompressError("took too long") from None
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    if proc.returncode != 0:
        raise CompressError(err.decode(errors="replace")[-300:].strip())
    return total


class Peaks:
    """The loudest sample of each piece of a recording, 0 to 100: the picture of one side."""

    BARS = 150

    def __init__(self, duration: int) -> None:
        self.bars = [0] * self.BARS
        self._samples = max(1, math.ceil(duration * 8 / self.BARS))  # 8 kHz
        self._at, self._rest = 0, b""

    def add(self, data: bytes) -> None:
        data = self._rest + data
        whole = len(data) // 2 * 2
        self._rest = data[whole:]
        pcm = memoryview(data[:whole]).cast("h")
        done = 0
        while done < len(pcm) and (bar := self._at // self._samples) < self.BARS:
            piece = pcm[done : done + self._samples - self._at % self._samples]
            loud = max(max(piece), -min(piece)) * 100 // 32768
            self.bars[bar] = max(self.bars[bar], loud)
            done += len(piece)
            self._at += len(piece)


async def compress(todo: Plan, work: Path) -> tuple[int, list[list[int]]]:
    """Write the files of a recording into ``work`` and check them; returns their size and the
    picture of each side."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise CompressError("ffmpeg is not installed")
    limit = 300 + todo.duration / 1000
    await _run(ffmpeg_args(ffmpeg, todo, work), limit)
    ends = [todo.duration, *(f[-1].ms + f[-1].duration - todo.start for _, f in todo.sides)]
    names = ["mix.ogg", *(f"side-{n}.ogg" for n in range(1, len(todo.sides) + 1))]
    total, peaks = 0, [Peaks(todo.duration) for _ in names]
    for name, expected, picture in zip(names, ends, peaks, strict=True):
        path = work / name
        decode = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
            "-protocol_whitelist", "file", "-f", "ogg", "-i", str(path),
            "-ar", "8000", "-ac", "1", "-f", "s16le", "pipe:1",
        ]  # fmt: skip
        got = await _run(decode, limit, picture.add) / 16
        if abs(got - expected) > 500 + expected / 1000:
            raise CompressError(f"{name} has {got:.0f} ms instead of {expected}")
        await asyncio.to_thread(_sync, path)
        total += path.stat().st_size
    return total, [p.bars for p in peaks[1:]]


def _sync(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------- room
@dataclass(frozen=True)
class Room:
    level: Level
    used: int  # bytes of all recordings, also those not compressed yet
    limit: int
    free: int | None  # on the disk
    waiting: int  # calls (or parts of calls) not finished yet


def _waiting(folders: Folders) -> tuple[int, int]:
    count = size = 0
    for folder in (folders.live, folders.done, folders.taken):
        for path in _list(folder):
            with contextlib.suppress(OSError):
                if path.name.endswith(".sln16"):
                    size += path.lstat().st_size
                    count += 1
    return count, size


async def room(db: AsyncSession, folders: Folders | None) -> Room:
    limit = (await load_settings(db)).max_gb * GIB
    used = int(await db.scalar(select(func.coalesce(func.sum(CallRecording.bytes), 0))) or 0)
    if folders is None or not folders.store.is_dir():
        return Room("unavailable", used, limit, None, 0)
    waiting, size = await asyncio.to_thread(_waiting, folders)
    used += size
    try:
        free = shutil.disk_usage(folders.store).free
    except OSError:
        return Room("unavailable", used, limit, None, waiting)
    level: Level = "ok"
    if free < RESERVE:
        level = "disk"
    elif used >= limit:
        level = "limit"
    elif used >= limit * WARN_AT:
        level = "near"
    return Room(level, used, limit, free, waiting)


# ---------------------------------------------------------------------------- the loop
class ChannelSource(Protocol):
    async def channels(self) -> list[dict[str, str]]: ...


class Recorder:
    """Takes in the recordings of calls, in the API."""

    def __init__(
        self,
        folders: Folders,
        sessionmaker: async_sessionmaker[AsyncSession],
        ami: ChannelSource | None,
    ) -> None:
        self.folders, self._sessions, self.ami = folders, sessionmaker, ami
        self._later: dict[str, tuple[int, float]] = {}  # call -> (failures, not before)

    async def renew(self) -> None:
        """Asterisk may begin new recordings only while there is room."""
        async with self._sessions() as db:
            level = (await room(db, self.folders)).level
        if level in ("ok", "near"):
            self.folders.sign.touch()
        else:
            self.folders.sign.unlink(missing_ok=True)

    async def _channels(self) -> set[str] | None:
        """Ids of the channels (and calls) in Asterisk now; None when it does not answer."""
        if self.ami is None:
            return None
        try:
            channels = await self.ami.channels()
        except AmiError:
            return None
        return {c[k] for c in channels for k in ("Uniqueid", "Linkedid") if c.get(k)}

    async def take_in(self) -> int:
        """Finish the recordings of all calls that are over; returns how many."""
        folders = self.folders
        if not any(_list(f) for f in (folders.live, folders.done, folders.taken)):
            return 0
        live = await self._channels()
        if live is None:
            return 0
        now = time.time()
        await asyncio.to_thread(take, folders, live, now)
        parts = [p for p in map(parse, _list(folders.taken)) if p]
        finished = 0
        for call in group(parts):
            if live & set().union(*(p.ids for p in call)):
                continue
            if now - max(p.path.lstat().st_mtime for p in call) < SETTLE_SECONDS:
                continue
            key = call[0].path.name
            failures, after = self._later.get(key, (0, 0.0))
            if time.monotonic() < after:
                continue
            try:
                await self._finish(call)
                self._later.pop(key, None)
                finished += 1
            except (CompressError, OSError, SQLAlchemyError) as exc:
                failures += 1
                wait = min(60 * 2**failures, 6 * 3600)
                self._later[key] = (failures, time.monotonic() + wait)
                log.warning("call recordings: %s failed (%s), again in %d s", key, exc, wait)
        return finished

    async def _finish(self, call: list[Part]) -> None:
        names = sorted(p.path.name for p in call)
        todo = plan(call)
        async with self._sessions() as db:
            stored = todo and await db.scalar(
                select(CallRecording.id).where(
                    CallRecording.call_ids.overlap(todo.ids),
                    CallRecording.sources.contains(names),
                )
            )
            if todo and not stored:
                row = CallRecording(
                    call_ids=todo.ids,
                    started_at=datetime.fromtimestamp(todo.start / 1000, UTC),
                    duration_ms=todo.duration,
                    state="incomplete" if todo.cut else "ready" if todo.sides else "silent",
                    parts=todo.parts,
                    sides=[who for who, _ in todo.sides],
                    folder="",
                    bytes=0,
                    peaks=[],
                    sources=names,
                )
                if todo.sides:
                    row.folder = todo.folder
                    row.bytes, row.peaks = await self._write(todo)
                db.add(row)
                await db.commit()
        # Only now: the compressed files are checked and the database knows them.
        for part in call:
            part.path.unlink(missing_ok=True)

    async def _write(self, todo: Plan) -> tuple[int, list[list[int]]]:
        work, target = self.folders.work / "call", self.folders.files(todo.folder)

        def clean() -> None:
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(mode=0o700)

        def publish() -> None:
            shutil.rmtree(target, ignore_errors=True)  # from a try that was cut off
            target.parent.mkdir(mode=0o700, exist_ok=True)
            work.rename(target)
            _sync(target)
            _sync(target.parent)

        await asyncio.to_thread(clean)
        result = await compress(todo, work)
        await asyncio.to_thread(publish)
        return result

    async def delete_old(self, now: datetime | None = None) -> int:
        """Delete recordings older than the setting; never kept longer than the call record."""
        async with self._sessions() as db:
            days = min((await load_settings(db)).keep_days, await retention_days(db))
            before = (now or datetime.now(UTC)) - timedelta(days=days)
            rows = list(
                await db.execute(
                    select(CallRecording.id, CallRecording.folder).where(
                        CallRecording.started_at < before
                    )
                )
            )
            for row in rows:
                await remove_files(self.folders, row.folder)
                await db.execute(delete(CallRecording).where(CallRecording.id == row.id))
                await db.commit()
        # Files the database does not know (a backup from before was restored) get old too.
        for path in _list(self.folders.store):
            for call in _list(path) if re.fullmatch("[0-9]{6}", path.name) else ():
                folder = f"{path.name}/{call.name}"
                if _FOLDER.fullmatch(folder) and int(folder[-13:]) < before.timestamp() * 1000:
                    await remove_files(self.folders, folder)
        await asyncio.to_thread(self._drop_leftovers, before.timestamp())
        return len(rows)

    def _drop_leftovers(self, before: float) -> None:
        """Audio that could not be finished, for whatever reason, is not kept longer either."""
        for folder in (self.folders.live, self.folders.done, self.folders.taken):
            for path in _list(folder):
                with contextlib.suppress(FileNotFoundError):
                    part = parse(path)
                    if part and part.ms < before * 1000 and path.lstat().st_mtime < before:
                        path.unlink()
                        log.warning("call recordings: %s was never finished, deleted", path.name)
        shutil.rmtree(self.folders.work / "call", ignore_errors=True)

    async def run(self, interval: float = 10.0) -> None:
        renewed = cleaned = -1e9
        while True:
            try:
                await asyncio.to_thread(self.folders.prepare)
                if time.monotonic() - renewed >= RENEW_SECONDS:
                    await self.renew()
                    renewed = time.monotonic()
                if await self.take_in():
                    renewed = -1e9  # the room has changed
                if time.monotonic() - cleaned >= 3600:
                    if deleted := await self.delete_old():
                        log.info("call recordings: deleted %d older than the setting", deleted)
                    cleaned = time.monotonic()
            except (OSError, SQLAlchemyError) as exc:
                log.warning("call recordings: %s, trying again", exc)
            except Exception:
                log.exception("call recordings: unexpected error, trying again")
            await asyncio.sleep(interval)


async def remove_files(folders: Folders, folder: str) -> None:
    """Delete the files first, the row after: a cut in between is repeated, never forgotten."""
    if not folder:
        return
    path = folders.files(folder)

    def remove() -> None:
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(path)

    await asyncio.to_thread(remove)


async def of_calls(db: AsyncSession, keys: list[str]) -> dict[str, CallRecording]:
    """The recording of each call (by the key of rpbx.call_records)."""
    if not keys:
        return {}
    rows = await db.scalars(
        select(CallRecording)
        .where(CallRecording.call_ids.overlap(keys))
        .order_by(CallRecording.state == "silent", CallRecording.id)
    )
    found: dict[str, CallRecording] = {}
    for row in rows:
        for call_id in row.call_ids:
            found.setdefault(call_id, row)
    return {key: found[key] for key in keys if key in found}

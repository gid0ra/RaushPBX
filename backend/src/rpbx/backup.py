"""Backups: one encrypted file with everything that makes this device this phone system.

The file is a tar.gz inside age encryption (rpbx.age):

    manifest.json     format, version, schema revision, tables, positions of the sequences
    secret-key        the RPBX_SECRET_KEY that the stored SIP passwords are encrypted with
    db/<table>/<n>    table data in pieces (COPY text format); no SQL, so nothing can be run
    sounds/ voicemail/ tftp/ tls/     files
    recordings/       recordings of calls, only when that is switched on; the manifest says so

The device's internal passwords (database, Redis, ARI, AMI) are not in it, and a restore does not
change those of the new device: stored secrets are encrypted again with the new device's own key.

A restore first unpacks and checks everything next to the running system and fills a second
database, then switches files and database. Until the switch nothing has changed. The rename of
the database is the moment that counts: ``recover`` (at every start) finishes or undoes the files
after a power cut in between.
"""

import asyncio
import errno
import gzip
import io
import json
import logging
import os
import re
import secrets
import shutil
import socket
import stat
import tarfile
import tempfile
import zlib
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

import asyncpg
import redis.asyncio as aioredis
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from redis.exceptions import RedisError
from sqlalchemy.engine import make_url

import rpbx.models  # noqa: F401  (registers all tables)
from rpbx import __version__, age, call_recordings, networks, setup
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.db import Base
from rpbx.db.migrate import alembic_config, upgrade
from rpbx.errors import AppError
from rpbx.network import PUBLIC_ADDRESS_KEY

log = logging.getLogger(__name__)

FORMAT = 1
MIN_PASSPHRASE = 12
SUFFIX = ".tar.gz.age"
STEM = "raushpbx-%Y%m%d-%H%M%S"
NAME = re.compile(r"raushpbx-\d{8}-\d{6}\.tar\.gz\.age")
RESTORED_KEY = "backup.restored"
STATUS_KEY = "backup.status"  # rpbx.backup_jobs
SETTINGS_KEY = "backup.settings"  # rpbx.backup_jobs
RECORDINGS = "recordings"
RESERVE = 1 << 30  # a backup stops before the disk is full: database and voicemail need room
PIECE = 4 << 20
UPLOAD = ".upload-"
WORK = ".restore"  # in every directory that is restored; renames work only within one mount
_TABLE = re.compile(r"[a-z][a-z0-9_]{0,62}")
_NOT_RESTORED = (setup.CODE_KEY, networks.PENDING_KEY, STATUS_KEY)


def _error(code: str, message: str, status: int = 422) -> AppError:
    return AppError(status, f"backup.{code}", message)


@dataclass(frozen=True)
class Area:
    """A directory with files that belong to the backup."""

    path: Path
    only: tuple[str, ...] = ()  # these files; empty = all


def areas(settings: Settings) -> dict[str, Area]:
    found = {
        "sounds": (settings.sounds_dir, ()),
        "voicemail": (settings.voicemail_dir, ()),
        "tftp": (settings.tftp_dir, ()),
        # tls/server is made again from these, and it is mounted into rpbx_web.
        "tls": (settings.tls_dir, ("ca/ca.pem", "ca/ca.key", "own.pem")),
    }
    known = {name: Area(Path(path), only) for name, (path, only) in found.items() if path}
    if settings.recordings_dir:
        try:
            store = call_recordings.Folders(settings.recordings_dir).checked_store()
            known[RECORDINGS] = Area(store)
        except OSError as exc:  # no reason not to start; _included refuses where it matters
            log.warning("backup: no folder for recordings of calls (%s)", exc)
    return known


def _included(settings: Settings, manifest: dict[str, Any]) -> dict[str, Area]:
    """What is in this backup. One without recordings leaves those on the device alone."""
    known = areas(settings)
    if not manifest.get(RECORDINGS):
        known.pop(RECORDINGS, None)
    elif settings.recordings_dir and RECORDINGS not in known:
        raise _error("failed", "The folder for recordings of calls is not usable", 500)
    return known


async def _with_recordings(db: asyncpg.Connection) -> bool:
    value = await db.fetchval("SELECT value FROM app_settings WHERE key = $1", SETTINGS_KEY)
    return bool(value and json.loads(value).get(RECORDINGS))


@contextmanager
def _one_at_a_time(settings: Settings) -> Iterator[Path]:
    """The backup directory, while no other backup or restore runs."""
    folder = Path(settings.backup_dir) if settings.backup_dir else None
    if folder is None or not os.access(folder, os.W_OK):
        raise _error("no_directory", "No backup directory; run deploy/prepare-host.sh once", 503)
    import fcntl  # not on Windows, where only the unit tests run

    with open(folder / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise _error("busy", "Another backup or restore is running", 409) from None
        for path in (*folder.glob(".work-*"), *folder.glob(".*.part")):  # after a power cut
            _remove(path)
        yield folder


class _Roomy:
    """A file that refuses to grow when the disk has less than RESERVE left."""

    def __init__(self, file: BinaryIO, folder: Path) -> None:
        self._file, self._folder = file, folder

    def write(self, data: bytes) -> int:
        if shutil.disk_usage(self._folder).free < RESERVE + len(data):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return self._file.write(data)


def check_passphrase(value: str) -> str:
    if len(value) < MIN_PASSPHRASE:
        raise _error("passphrase_too_short", f"At least {MIN_PASSPHRASE} characters")
    return value


# ---------------------------------------------------------------------- database
async def _connect(settings: Settings, database: str | None = None) -> asyncpg.Connection:
    url = make_url(settings.database_url)
    return await asyncpg.connect(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        database=database or url.database,
    )


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def _describe(db: asyncpg.Connection) -> dict[str, Any]:
    rows = await db.fetch(
        "SELECT table_name, column_name FROM information_schema.columns"
        " JOIN information_schema.tables USING (table_schema, table_name)"
        " WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
        " AND table_name <> 'alembic_version' AND is_generated = 'NEVER'"
        " ORDER BY table_name, ordinal_position"
    )
    tables: dict[str, list[str]] = {}
    for table, column in rows:
        tables.setdefault(table, []).append(column)
    sequences = await db.fetch(
        "SELECT sequencename, last_value FROM pg_sequences"
        " WHERE schemaname = 'public' AND last_value IS NOT NULL"
    )
    revision = await db.fetchval("SELECT version_num FROM alembic_version")
    return {"revision": revision, "tables": tables, "sequences": dict(map(tuple, sequences))}


async def _dump_table(
    db: asyncpg.Connection, table: str, columns: list[str], add: Callable[[str, bytes], None]
) -> None:
    """The table goes into the archive in pieces; nothing readable is written to the disk."""
    buffer, count, error = bytearray(), 0, None

    async def piece() -> None:
        nonlocal count
        await asyncio.to_thread(add, f"db/{table}/{count:06}", bytes(buffer))
        buffer.clear()
        count += 1

    async def write(data: bytes) -> None:
        nonlocal error
        if error is None:
            buffer.extend(data)
            try:
                if len(buffer) >= PIECE:
                    await piece()
            except OSError as exc:  # raised in here, asyncpg would wait forever
                error = exc

    await db.copy_from_table(table, output=write, columns=columns)
    if error is not None:
        raise error
    await piece()


def _secret_columns() -> Iterator[tuple[str, str]]:
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if column.name.endswith("_enc"):
                yield table.name, column.name


async def _fill(
    settings: Settings, database: str, manifest: dict[str, Any], folder: Path, old_key: str
) -> None:
    """Make the second database: the backup's schema, its data, then today's schema."""
    db = await _connect(settings)
    try:
        await db.execute(f"DROP DATABASE IF EXISTS {_quoted(database)} WITH (FORCE)")
        await db.execute(f"CREATE DATABASE {_quoted(database)} TEMPLATE template0")
    finally:
        await db.close()
    url = make_url(settings.database_url).set(database=database)
    url_text = url.render_as_string(hide_password=False)
    await asyncio.to_thread(upgrade, url_text, manifest["revision"], 0)
    db = await _connect(settings, database)
    try:
        async with db.transaction():
            names = ", ".join(map(_quoted, manifest["tables"]))
            await db.execute(f"TRUNCATE {names}")  # rows made by migrations
            # The tables come in any order; the data was consistent when it was read.
            await db.execute("SET LOCAL session_replication_role = replica")
            for table, columns in manifest["tables"].items():
                await db.copy_to_table(table, source=folder / table, columns=columns)
            for sequence, value in manifest["sequences"].items():
                await db.execute("SELECT setval($1::text::regclass, $2)", _quoted(sequence), value)
    finally:
        await db.close()
    await asyncio.to_thread(upgrade, url_text, "head", 0)

    old, new = SecretBox(old_key), SecretBox(settings.secret_key)
    db = await _connect(settings, database)
    try:
        async with db.transaction():
            for table, column in _secret_columns():
                t, c = _quoted(table), _quoted(column)
                for row in await db.fetch(f"SELECT id, {c} FROM {t} WHERE {c} IS NOT NULL"):  # noqa: S608
                    await db.execute(
                        f"UPDATE {t} SET {c} = $1 WHERE id = $2",  # noqa: S608
                        new.encrypt(old.decrypt(row[1])),
                        row[0],
                    )
            await db.execute("DELETE FROM app_settings WHERE key = ANY($1)", list(_NOT_RESTORED))
            for key, text in await db.fetch("SELECT key, value FROM app_settings"):
                value = json.loads(text)
                names = [n for n in value if n.endswith("_enc")] if isinstance(value, dict) else []
                if names:
                    value |= {n: new.encrypt(old.decrypt(value[n])) for n in names if value[n]}
                    await db.execute(
                        "UPDATE app_settings SET value = $1 WHERE key = $2", json.dumps(value), key
                    )
    finally:
        await db.close()


async def _keep_own(settings: Settings, database: str) -> None:
    """A restore must not lock the admin out: this device keeps its own networks and address, and
    there must be somebody who can sign in."""
    keys = [networks.PHONE_KEY, networks.MANAGEMENT_KEY, PUBLIC_ADDRESS_KEY]
    db = await _connect(settings)
    try:
        new_device = not await db.fetchval("SELECT EXISTS (SELECT FROM users)")
        own = dict(
            map(
                tuple,
                await db.fetch("SELECT key, value FROM app_settings WHERE key = ANY($1)", keys),
            )
        )
    finally:
        await db.close()
    db = await _connect(settings, database)
    try:
        async with db.transaction():
            admins = "SELECT EXISTS (SELECT FROM users WHERE role = 'admin' AND is_active)"
            if not await db.fetchval(admins):
                raise _error("no_admin", "Nobody could sign in as an admin with this backup")
            if new_device:
                # It knows only its default so far. The phones of the backup are welcome too, and
                # its public address; who may open the panel stays as it is.
                own.pop(networks.PHONE_KEY, None)
                stored = await db.fetchval(
                    "SELECT value FROM app_settings WHERE key = $1", networks.PHONE_KEY
                )
                if stored:
                    own[networks.PHONE_KEY] = json.dumps(
                        networks.joined(json.loads(stored), settings.lan_cidr)
                    )
                keys.remove(PUBLIC_ADDRESS_KEY)
                own.pop(PUBLIC_ADDRESS_KEY, None)
            await db.execute("DELETE FROM app_settings WHERE key = ANY($1)", keys)
            for key, value in own.items():
                await db.execute(
                    "INSERT INTO app_settings (key, value) VALUES ($1, $2)", key, value
                )
    finally:
        await db.close()


async def _switch_database(settings: Settings, new: str, old: str) -> None:
    """``new`` becomes the database in use, in one transaction."""
    current = make_url(settings.database_url).database or "rpbx"
    db = await _connect(settings, "postgres")
    try:
        await db.execute(f"DROP DATABASE IF EXISTS {_quoted(old)} WITH (FORCE)")
        for attempt in range(10):
            await db.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = ANY($1)",
                [current, new],
            )
            try:
                async with db.transaction():
                    await db.execute(f"ALTER DATABASE {_quoted(current)} RENAME TO {_quoted(old)}")
                    await db.execute(f"ALTER DATABASE {_quoted(new)} RENAME TO {_quoted(current)}")
                return
            except asyncpg.ObjectInUseError:  # somebody was faster and connected again
                if attempt == 9:
                    raise
    finally:
        await db.close()


async def _drop(settings: Settings, database: str) -> None:
    db = await _connect(settings, "postgres")
    try:
        await db.execute(f"DROP DATABASE IF EXISTS {_quoted(database)} WITH (FORCE)")
    finally:
        await db.close()


# ---------------------------------------------------------------------- create
def _read(name: str, folder_fd: int | None = None) -> tuple[int, bytes] | None:
    """Mode and content of a regular file. Asterisk can write to the voicemail directory, so a
    link in it is never followed, and what is checked is the file that is read."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder_fd)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ELOOP, errno.ENXIO):  # just deleted; link; socket
            return None
        raise
    with open(fd, "rb") as file:
        mode = os.fstat(fd).st_mode
        return (mode, file.read()) if stat.S_ISREG(mode) else None


def _contents(area: Area) -> Iterator[tuple[str, int, bytes]]:
    if area.only:
        for name in area.only:
            if found := _read(str(area.path / name)):
                yield name, *found
        return
    for folder, folders, names, fd in os.fwalk(area.path):  # does not follow links
        folders[:] = sorted(filter(_good_name, folders))
        for name in sorted(filter(_good_name, names)):
            if found := _read(name, fd):
                yield Path(folder, name).relative_to(area.path).as_posix(), *found


@contextmanager
def _archive(folder: Path, passphrase: str) -> Iterator[tuple[Path, Callable[..., None]]]:
    """A new backup file under a hidden name."""
    part = folder / f".{secrets.token_hex(8)}{SUFFIX}.part"
    try:
        with open(part, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            with (
                age.Writer(_Roomy(out, folder), passphrase) as encrypted,
                gzip.GzipFile(fileobj=encrypted, mode="wb", compresslevel=6) as packed,
                tarfile.open(fileobj=packed, mode="w|", format=tarfile.PAX_FORMAT) as tar,
            ):

                def add(name: str, data: bytes, mode: int = 0o600) -> None:
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = len(data), mode
                    tar.addfile(info, io.BytesIO(data))

                yield part, add
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def created(name: str) -> datetime | None:
    """The moment in the name of a backup; None when it is not the name of one."""
    if not NAME.fullmatch(name):
        return None
    try:
        return datetime.strptime(name[: -len(SUFFIX)], STEM).replace(tzinfo=UTC)
    except ValueError:  # such as month 13
        return None


def _publish(part: Path, moment: datetime) -> Path:
    """Give a complete file its name. A backup that is there already is never replaced."""
    while True:
        target = part.with_name(f"{moment:{STEM}}{SUFFIX}")
        try:
            os.link(part, target)
        except FileExistsError:
            moment += timedelta(seconds=1)
            continue
        part.unlink()
        return target


async def create(settings: Settings, passphrase: str, recordings: bool | None = None) -> Path:
    """Write a new backup into the backup directory. ``recordings``: of calls too; None = as set."""
    check_passphrase(passphrase)
    with _one_at_a_time(settings) as backups:
        now = datetime.now(UTC)
        db = await _connect(settings)
        try:
            with _archive(backups, passphrase) as (part, add):
                async with db.transaction(isolation="repeatable_read", readonly=True):
                    manifest = {
                        "format": FORMAT,
                        "version": __version__,
                        "created": now.isoformat(timespec="seconds"),
                        "device": socket.gethostname(),
                        RECORDINGS: await _with_recordings(db)
                        if recordings is None
                        else recordings,
                        **await _describe(db),
                    }
                    add("manifest.json", json.dumps(manifest).encode())
                    add("secret-key", settings.secret_key.encode())
                    for table, columns in manifest["tables"].items():
                        await _dump_table(db, table, columns, add)
                await asyncio.to_thread(_add_files, _included(settings, manifest), add)
        except OSError as exc:
            raise _disk_error(exc) from exc
        finally:
            await db.close()
        # Read it back like a restore would; only then it counts.
        try:
            await asyncio.to_thread(_entries, settings, part, passphrase)
            target = _publish(part, now)
        except AppError as exc:
            raise _error("failed", f"The new backup is not usable: {exc.message}", 500) from exc
        except OSError as exc:
            raise _disk_error(exc) from exc
        finally:
            part.unlink(missing_ok=True)
    log.info("backup: %s written", target.name)
    return target


def _add_files(included: dict[str, Area], add: Callable[..., None]) -> None:
    for name, area in included.items():
        for relative, mode, content in _contents(area):
            add(f"{name}/{relative}", content, mode & 0o666)


def files(settings: Settings) -> list[Path]:
    """The finished backups, newest first."""
    folder = Path(settings.backup_dir) if settings.backup_dir else None
    if folder is None or not os.access(folder, os.R_OK | os.X_OK):
        return []
    return sorted((p for p in folder.iterdir() if created(p.name)), reverse=True)


def find(settings: Settings, name: str) -> Path:
    for path in files(settings):
        if path.name == name:
            return path
    raise _error("not_found", "No such backup", 404)


def try_passphrase(path: Path, passphrase: str) -> None:
    """Fails at once when the pass phrase is wrong; the rest of the file is checked later."""
    try:
        with open(path, "rb") as file:
            age.Reader(file, passphrase)
    except age.WrongPassphrase:
        raise _error("wrong_passphrase", "Wrong pass phrase") from None
    except age.AgeError as exc:
        raise _wrong(str(exc)) from exc


def holds_recordings(path: Path, passphrase: str) -> bool:
    """Does this backup replace the recordings of calls? Reads only its beginning."""
    try:
        with (
            open(path, "rb") as encrypted,
            io.BufferedReader(age.Reader(encrypted, passphrase)) as plain,
            gzip.GzipFile(fileobj=plain) as packed,
            tarfile.open(fileobj=packed, mode="r|") as tar,
        ):
            info = tar.next()
            data = tar.extractfile(info) if info and info.name == "manifest.json" else None
            manifest = json.loads(data.read()) if data else None
    except age.WrongPassphrase:
        raise _error("wrong_passphrase", "Wrong pass phrase") from None
    except (age.AgeError, tarfile.TarError, OSError, EOFError, zlib.error, ValueError) as exc:
        raise _wrong(str(exc)) from exc
    _check_manifest(manifest)
    return bool(manifest.get(RECORDINGS))


async def receive(settings: Settings, name: str, stream: AsyncIterator[bytes]) -> Path:
    """Store an uploaded backup next to the others."""
    folder = Path(settings.backup_dir) if settings.backup_dir else None
    if folder is None or not os.access(folder, os.W_OK):
        raise _error("no_directory", "No backup directory; run deploy/prepare-host.sh once", 503)
    found = NAME.search(name)  # browsers add " (1)" and the like
    now = datetime.now(UTC)
    moment = created(found[0]) if found else None
    if moment is None or moment > now:
        moment = now
    part = folder / f"{UPLOAD}{secrets.token_hex(8)}"
    try:
        with open(part, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            file, start = _Roomy(out, folder), b""
            async for data in stream:
                if len(start) < len(age.MAGIC):
                    start += data[: len(age.MAGIC)]
                    if not age.MAGIC.startswith(start[: len(age.MAGIC)]):
                        raise _wrong("not a backup")
                await asyncio.to_thread(file.write, data)
            if len(start) < len(age.MAGIC):
                raise _wrong("not a backup")
            await asyncio.to_thread(os.fsync, out.fileno())
        return _publish(part, moment)
    except OSError as exc:
        raise _disk_error(exc) from exc
    finally:
        part.unlink(missing_ok=True)


def _disk_error(exc: OSError) -> AppError:
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return _error("no_space", "Not enough free disk space", 507)
    if exc.errno in (errno.EACCES, errno.EPERM):
        return _error(
            "no_permission", f"No access to {exc.filename}; run deploy/prepare-host.sh once", 500
        )
    return _error("failed", f"The backup could not be read or written: {exc.strerror}", 500)


# ---------------------------------------------------------------------- restore: check
def _wrong(message: str) -> AppError:
    return _error("damaged", f"The backup is damaged: {message}")


def _check_manifest(manifest: Any) -> None:
    if not isinstance(manifest, dict) or not isinstance(manifest.get("format"), int):
        raise _wrong("no manifest")
    script = ScriptDirectory.from_config(alembic_config(""))
    try:
        known = script.get_revision(manifest.get("revision")) is not None
    except CommandError:
        known = False
    if manifest["format"] > FORMAT or not known:
        version = manifest.get("version")
        raise _error("newer", f"The backup is from a newer version ({version}); update first")
    tables, sequences = manifest.get("tables"), manifest.get("sequences")
    if (
        not isinstance(tables, dict)
        or not tables
        or not isinstance(sequences, dict)
        or not all(_TABLE.fullmatch(t) and isinstance(c, list) and c for t, c in tables.items())
        or not all(_TABLE.fullmatch(s) and isinstance(v, int) for s, v in sequences.items())
    ):
        raise _wrong("bad manifest")


def _write_new(area: Area, work: Path, relative: PurePosixPath, mode: int, data: BinaryIO) -> None:
    owner = area.path.stat()
    folder_mode = 0o700 if area.only else owner.st_mode & 0o7777
    folder = work / "new"
    for part in relative.parts[:-1]:
        folder = folder / part
        if not folder.exists():
            folder.mkdir()
            os.chown(folder, -1, owner.st_gid)
            os.chmod(folder, folder_mode)
    target = folder / relative.name
    with open(target, "xb") as file:
        shutil.copyfileobj(data, _Roomy(file, area.path))
    os.chown(target, -1, owner.st_gid)
    os.chmod(target, mode & 0o666)


def _good_name(name: str) -> bool:
    """The same rule for what goes into a backup and what a restore accepts."""
    odd = any(c in "\\\0" or "\ud800" <= c <= "\udfff" for c in name)
    return not (odd or name.startswith("."))


def _entries(
    settings: Settings,
    source: Path,
    passphrase: str,
    on_table: Callable[[str, BinaryIO], None] = lambda *_: None,
    on_file: Callable[[str, PurePosixPath, int, BinaryIO], None] = lambda *_: None,
) -> tuple[Any, str]:
    """Read the whole file and check everything in it; returns the manifest and the secret key."""
    known = areas(settings)
    manifest, key, seen, tables = None, None, set(), {}

    def entry(info: tarfile.TarInfo, data: BinaryIO) -> None:
        nonlocal manifest, key, tables
        path = PurePosixPath(info.name)
        if path.is_absolute() or str(path) != info.name or info.name in seen:
            raise _wrong("unexpected entry")
        if not all(map(_good_name, path.parts)):
            raise _wrong("unexpected name")
        seen.add(info.name)
        top, rest = path.parts[0], PurePosixPath(*path.parts[1:])
        if manifest is None:
            if info.name != "manifest.json":
                raise _wrong("no manifest")
            manifest = json.loads(data.read())
            _check_manifest(manifest)
            tables = dict.fromkeys(manifest["tables"], 0)
        elif info.name == "secret-key":
            key = data.read().decode()
        elif top == "db" and len(rest.parts) == 2 and rest.parts[0] in tables:
            table = rest.parts[0]
            if rest.name != f"{tables[table]:06}":
                raise _wrong("a piece of a table is missing")
            tables[table] += 1
            on_table(table, data)
        elif len(path.parts) > 1 and (
            top in ("sounds", "voicemail", "tftp", "tls")
            or (top == RECORDINGS and manifest.get(RECORDINGS))
        ):
            if (area := known.get(top)) is None:
                return
            if area.only and str(rest) not in area.only:
                raise _wrong("unexpected file")
            on_file(top, rest, info.mode, data)
        else:
            raise _wrong("unexpected entry")

    try:
        with (
            open(source, "rb") as encrypted,
            io.BufferedReader(age.Reader(encrypted, passphrase)) as plain,
            gzip.GzipFile(fileobj=plain) as packed,
        ):
            with tarfile.open(fileobj=packed, mode="r|") as tar:
                for info in tar:
                    data = tar.extractfile(info) if info.isreg() else None
                    if data is None:
                        raise _wrong("unexpected entry")
                    entry(info, data)
            # Read to the very end: only then is the file known to be complete.
            while packed.read(1 << 20):
                pass
            while plain.read(1 << 20):
                pass
    except age.WrongPassphrase:
        raise _error("wrong_passphrase", "Wrong pass phrase") from None
    except (age.AgeError, tarfile.TarError, gzip.BadGzipFile, EOFError, zlib.error) as exc:
        raise _wrong(str(exc)) from exc
    except (ValueError, KeyError, UnicodeError) as exc:
        raise _wrong("unreadable content") from exc
    if manifest is None or key is None or len(key) < 32:
        raise _wrong("not complete")
    if not all(tables.values()):
        raise _wrong("a table is missing")
    return manifest, key


def _unpack(
    settings: Settings, works: dict[str, Path], source: Path, passphrase: str, folder: Path
) -> tuple[Any, str]:
    """Check the whole file and put everything next to its later place."""
    known = areas(settings)

    def table(name: str, data: BinaryIO) -> None:
        with open(folder / name, "ab") as file:
            shutil.copyfileobj(data, _Roomy(file, folder))

    def file(top: str, name: PurePosixPath, mode: int, data: BinaryIO) -> None:
        _write_new(known[top], works[top], name, mode, data)

    return _entries(settings, source, passphrase, table, file)


# ---------------------------------------------------------------------- restore: switch
def _current(area: Area) -> list[Path]:
    """What a restore replaces in a directory: hidden entries and tls/server stay."""
    if area.only:
        names = dict.fromkeys(PurePosixPath(o).parts[0] for o in area.only)
        return [p for p in (area.path / n for n in names) if p.exists()]
    return [p for p in area.path.iterdir() if not p.name.startswith(".")]


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


@contextmanager
def _work(area: Area) -> Iterator[Path]:
    """The restore's own directory inside an area. Asterisk owns the voicemail directory and could
    put another one in its place, so it has to be ours and is used through its descriptor."""
    fd = os.open(area.path / WORK, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        found = os.fstat(fd)
        if found.st_uid != os.geteuid() or found.st_mode & 0o077:
            raise PermissionError(errno.EPERM, "not made by a restore", str(area.path / WORK))
        yield Path(f"/proc/self/fd/{fd}")
    finally:
        os.close(fd)


def _prepare(area: Area) -> None:
    _remove(area.path / WORK)
    (area.path / WORK).mkdir(mode=0o700)
    with _work(area) as work:
        (work / "new").mkdir()
        (work / "old").mkdir()


def _switch_files(area: Area, work: Path, moved: Path) -> None:
    for path in _current(area):
        path.rename(work / "old" / path.name)
    moved.touch()  # from here on everything in the directory is new
    for path in list((work / "new").iterdir()):
        target = area.path / path.name
        _remove(target)  # Asterisk may have made a mailbox directory in this moment
        path.rename(target)


def _undo_files(area: Area, moved: Path) -> None:
    """Can be interrupted and called again at any point."""
    with _work(area) as work:
        if moved.exists():
            for path in _current(area):
                _remove(path)
            moved.unlink()  # before the first old file is back: a second call must not remove it
        for path in list((work / "old").iterdir()):
            target = area.path / path.name
            _remove(target)
            path.rename(target)
    _remove(area.path / WORK)


async def _restored_id(settings: Settings) -> str | None:
    db = await _connect(settings)
    try:
        value = await db.fetchval("SELECT value FROM app_settings WHERE key = $1", RESTORED_KEY)
    finally:
        await db.close()
    return json.loads(value).get("id") if value else None


async def _end_sessions(settings: Settings) -> None:
    """Sessions name users by their id, which is somebody else in another database."""
    redis = aioredis.from_url(settings.redis_url)
    try:
        await redis.flushdb()
    finally:
        await redis.aclose()


async def _settle(settings: Settings, state: Path) -> None:
    """Finish or undo the last restore; the database in use decides which."""
    if not (state / "id").exists():
        _remove(state)
        return
    done = (state / "id").read_text() == await _restored_id(settings)
    failed = False
    for name, area in areas(settings).items():
        try:
            if done:
                _remove(area.path / WORK)
            else:
                _undo_files(area, state / name)
        except FileNotFoundError:
            pass  # not begun, or settled before
        except OSError:  # one directory must not keep the phone system from starting
            log.exception("restore: %s could not be put in order", area.path)
            failed = True
    if done:
        await _end_sessions(settings)
    if not failed:
        _remove(state)


async def recover(settings: Settings) -> None:
    """At every start, before the API answers: settle an interrupted restore, end the sessions
    after a completed one, and remove what a power cut left."""
    try:
        with _one_at_a_time(settings) as backups:
            await _settle(settings, backups / WORK)
            for path in backups.glob(f"{UPLOAD}*"):
                _remove(path)
            base = make_url(settings.database_url).database or "rpbx"
            for name in (f"{base}_restore", f"{base}_previous"):
                await _drop(settings, name)
    except AppError as exc:
        log.info("backup: %s", exc.message)


async def restore(settings: Settings, source: Path, passphrase: str, actor: str) -> dict[str, Any]:
    """Replace everything with the content of a backup; returns its manifest. The processes that
    use the database must start again afterwards."""
    with _one_at_a_time(settings) as backups, ExitStack() as opened:
        state = backups / WORK
        await _settle(settings, state)
        restore_id = secrets.token_hex(8)
        base = make_url(settings.database_url).database or "rpbx"
        new, old = f"{base}_restore", f"{base}_previous"
        try:
            state.mkdir(mode=0o700)
            (state / "id").write_text(restore_id)
            works = {}
            for name, area in areas(settings).items():
                _prepare(area)
                works[name] = opened.enter_context(_work(area))
            with tempfile.TemporaryDirectory(dir=backups, prefix=".work-") as work:
                manifest, key = await asyncio.to_thread(
                    _unpack, settings, works, source, passphrase, Path(work)
                )
                try:
                    await _fill(settings, new, manifest, Path(work), key)
                except (asyncpg.PostgresError, ValueError) as exc:
                    raise _wrong(f"the data does not fit ({type(exc).__name__})") from exc
            await _keep_own(settings, new)
            await _note(settings, new, restore_id, manifest, actor)
            for name, area in _included(settings, manifest).items():
                await asyncio.to_thread(_switch_files, area, works[name], state / name)
            await _switch_database(settings, new, old)
        except BaseException as exc:
            await _settle(settings, state)
            await _drop(settings, new)
            if isinstance(exc, OSError):
                raise _disk_error(exc) from exc
            raise
        # The restore is done. ``state`` stays: the next start ends the sessions once more, also
        # one that began with the old database in the moment of the switch, and cleans up what
        # could not be cleaned up here.
        try:
            await _end_sessions(settings)
            for area in areas(settings).values():
                _remove(area.path / WORK)
            await _drop(settings, old)
        except (RedisError, OSError, asyncpg.PostgresError):
            log.exception("restore: cleaning up is left for the next start")
    log.info("restore: backup of %s from version %s is in use",
             manifest.get("created"), manifest.get("version"))  # fmt: skip
    return manifest


async def _note(
    settings: Settings, database: str, restore_id: str, manifest: dict[str, Any], actor: str
) -> None:
    details = {"created": manifest.get("created"), "version": manifest.get("version")}
    db = await _connect(settings, database)
    try:
        async with db.transaction():
            await db.execute(
                "INSERT INTO app_settings (key, value) VALUES ($1, $2)"
                " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                RESTORED_KEY,
                json.dumps({"id": restore_id, **details}),
            )
            await db.execute(
                "INSERT INTO audit_log (actor, action, target, details) VALUES ($1, $2, $3, $4)",
                actor,
                "backup.restored",
                "backup",
                json.dumps(details),
            )
    finally:
        await db.close()

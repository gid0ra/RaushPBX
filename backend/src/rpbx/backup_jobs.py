"""Backups made by the panel: one at a time in the background, on demand or by a schedule.

The pass phrase is kept encrypted in the settings, because the schedule needs it. It is never
shown again. The state of the last run is kept in the database, so it survives a restart, and a
backup that was missed while the server was off is made at the next start.
"""

import asyncio
import contextlib
import logging
import os
import signal
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import backup, backup_copy, networks, setup
from rpbx.audit import audit
from rpbx.call_settings import pbx_timezone
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.models import AppSetting

log = logging.getLogger(__name__)

SETTINGS_KEY = backup.SETTINGS_KEY
TARGET_KEY = "backup.target"
KEEP = 7
RETRY = timedelta(hours=1)  # a copy that failed
LATE = timedelta(hours=2)  # after this a scheduled backup is overdue


@dataclass
class Schedule:
    enabled: bool = False
    time: str = "03:00"
    weekday: int | None = None  # 0 = Monday; None = every day
    recordings: bool = False  # recordings of calls too; read by rpbx.backup
    since: str | None = None  # the schedule counts from here
    passphrase_enc: str | None = None


@dataclass
class StoredTarget:
    """Where copies go; the fields of backup_copy.Target, with the password encrypted."""

    kind: str = ""
    host: str = ""
    username: str = ""
    port: int | None = None
    share: str = ""
    folder: str = ""
    host_key: str = ""
    password_enc: str | None = None

    def open(self, box: SecretBox) -> backup_copy.Target:
        fields = asdict(self)
        password = box.decrypt(fields.pop("password_enc") or "")
        return backup_copy.Target(**fields, password=password)


@dataclass
class Status:
    """The last run, and the last one that succeeded."""

    at: str | None = None
    ok: bool = True
    error: str | None = None
    last_good: str | None = None
    slot: str | None = None  # the last scheduled moment that was dealt with
    copy_at: str | None = None
    copy_error: str | None = None
    copy_good: str | None = None
    restore_at: str | None = None  # one that failed; a good one starts with a new status
    restore_error: str | None = None
    copied: list[str] = field(default_factory=list)  # files on the target that are ours


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


async def _load(db: AsyncSession, key: str, kind: type) -> Any:
    row = await db.get(AppSetting, key)
    value = row.value if row and isinstance(row.value, dict) else {}
    return kind(**{k: v for k, v in value.items() if k in kind.__dataclass_fields__})


async def store(db: AsyncSession, key: str, value: Any) -> None:
    row = await db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=asdict(value)))
    else:
        row.value = asdict(value)


async def schedule(db: AsyncSession) -> Schedule:
    return await _load(db, SETTINGS_KEY, Schedule)


async def target(db: AsyncSession) -> StoredTarget | None:
    found = await _load(db, TARGET_KEY, StoredTarget)
    return found if found.kind else None


async def status(db: AsyncSession) -> Status:
    return await _load(db, backup.STATUS_KEY, Status)


def last_slot(plan: Schedule, now: datetime, zone: ZoneInfo) -> datetime:
    """The latest scheduled moment that is not in the future."""
    at, today = time.fromisoformat(plan.time), now.astimezone(zone).date()
    for back in range(9):
        day = today - timedelta(days=back)
        slot = datetime.combine(day, at, zone).astimezone(UTC)
        if slot <= now and plan.weekday in (None, day.weekday()):
            return slot
    raise AssertionError("every weekday comes within nine days")


def due(plan: Schedule, state: Status, now: datetime, zone: ZoneInfo) -> datetime | None:
    if not plan.enabled or not plan.passphrase_enc:
        return None
    slot = last_slot(plan, now, zone)
    done = [datetime.fromisoformat(v) for v in (plan.since, state.slot) if v]
    return slot if all(slot > d for d in done) else None


def problems(plan: Schedule, state: Status, now: datetime, zone: ZoneInfo) -> list[str]:
    """What the panel warns about until it is solved."""
    found = []
    if state.error:
        found.append("backup_failed")
    if state.copy_error:
        found.append("copy_failed")
    if plan.enabled and not state.error:
        slot = last_slot(plan, now - LATE, zone)
        began = plan.since is None or slot > datetime.fromisoformat(plan.since)
        good = state.last_good and datetime.fromisoformat(state.last_good) >= slot
        if began and not good:
            found.append("overdue")
    return found


def restart() -> None:
    """End this process in good order; Docker starts it again with the restored database."""
    os.kill(os.getpid(), signal.SIGTERM)


class BackupJobs:
    def __init__(
        self, settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], box: SecretBox
    ) -> None:
        self._settings, self._sessionmaker, self._box = settings, sessionmaker, box
        self._loop: asyncio.Task | None = None
        self._job: asyncio.Task | None = None
        self.restoring = False

    def start(self) -> None:
        if self._settings.backup_dir:
            self._loop = asyncio.create_task(self._watch(), name="backup-schedule")

    async def stop(self) -> None:
        tasks = [t for t in (self._loop, self._job) if t]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def running(self) -> bool:
        return self._job is not None and not self._job.done()

    async def begin(self, slot: datetime | None = None) -> None:
        """Start a backup in the background; the result is in ``status``."""
        if self.running:
            raise AppError(409, "backup.busy", "Another backup or restore is running")
        passphrase = await self._saved_passphrase()
        if self.running:
            raise AppError(409, "backup.busy", "Another backup or restore is running")
        self._job = asyncio.create_task(self._run(passphrase, slot), name="backup")

    async def make_now(self, actor: str) -> Path:
        """For the command line: the same as the panel's button, but it waits and raises."""
        passphrase = await self._saved_passphrase()
        async with self._sessionmaker() as db:
            audit(db, "backup.started", actor=actor, target="backup")
            await db.commit()
        path, error = await self._make(passphrase, None)
        if path is not None:
            await self._copy(path)
        if path is None or error:
            raise AppError(500, error or "backup.failed", f"The backup failed ({error})")
        return path

    async def _saved_passphrase(self) -> str:
        async with self._sessionmaker() as db:
            plan = await schedule(db)
        if not plan.passphrase_enc:
            raise AppError(422, "backup.passphrase_needed", "Set a pass phrase first")
        return self._box.decrypt(plan.passphrase_enc)

    async def _run(self, passphrase: str, slot: datetime | None) -> None:
        path, _ = await self._make(passphrase, slot)
        if path is not None:
            await self._copy(path)

    async def _make(self, passphrase: str, slot: datetime | None) -> tuple[Path | None, str | None]:
        """Make a backup and store the result: the file and the code of an error."""
        error = path = None
        try:
            path = await backup.create(self._settings, passphrase)
            # Only now that a new good one is there (create reads it back).
            for old in backup.files(self._settings)[KEEP:]:
                old.unlink(missing_ok=True)
        except AppError as exc:
            error = exc.code
        except Exception:  # the panel has to say so, whatever it was
            log.exception("backup failed")
            error = "backup.failed"
        if error:
            log.error("backup: not made (%s)", error)
        if error == "backup.busy":
            # Another process (panel or command line) is making one; that is not a failure to
            # warn about, and a scheduled backup is tried again.
            return None, error
        now = _now()
        async with self._status() as state:
            state.at, state.ok, state.error = now, error is None, error
            state.last_good = state.last_good if error else now
            state.slot = slot.isoformat() if slot else state.slot
        return path, error

    async def begin_restore(
        self, path: Path, passphrase: str, actor: str, new_device: bool
    ) -> None:
        """Replace everything with a backup, in the background. The API starts again afterwards."""
        await asyncio.to_thread(backup.try_passphrase, path, passphrase)
        async with self._sessionmaker() as db:
            # The setup takes the same lock to make the first user: either it is done and this is
            # refused, or it finds ``restoring``.
            await networks.lock(db)
            if new_device and not await setup.needed(db):
                raise AppError(409, "setup.done", "This device is set up already")
            own = None  # a new device has nothing to save
            if not new_device:
                stored = (await schedule(db)).passphrase_enc
                own = self._box.decrypt(stored) if stored else passphrase
            if self.running:
                raise AppError(409, "backup.busy", "Another backup or restore is running")
            self.restoring = True
            self._job = asyncio.create_task(
                self._restore(path, passphrase, own, actor), name="restore"
            )

    async def _restore(self, path: Path, passphrase: str, own: str | None, actor: str) -> None:
        error = None
        try:
            if own is not None:
                # Everything that gets replaced has to be in it, whatever is set for other backups.
                replaced = await asyncio.to_thread(backup.holds_recordings, path, passphrase)
                safety = await backup.create(self._settings, own, replaced or None)
                log.info("restore: %s has the state from before", safety.name)
            await backup.restore(self._settings, path, passphrase, actor)
        except AppError as exc:
            error = exc.code
        except Exception:
            log.exception("restore failed")
            error = "backup.restore_failed"
        finally:
            self.restoring = False
        if error is None:
            restart()
            return
        log.error("restore: nothing was changed (%s)", error)
        async with self._status() as state:
            state.restore_at, state.restore_error = _now(), error

    @contextlib.asynccontextmanager
    async def _status(self) -> AsyncIterator[Status]:
        """Change the stored status."""
        try:
            async with self._sessionmaker() as db:
                state = await status(db)
                yield state
                await store(db, backup.STATUS_KEY, state)
                await db.commit()
        except SQLAlchemyError:
            log.exception("backup: the result could not be stored")

    async def _copy(self, path: Path) -> None:
        async with self._sessionmaker() as db:
            stored, state = await target(db), await status(db)
        if stored is None:
            return
        # Only what this device copied there; other files are not ours.
        names = [n for n in state.copied if n != path.name] + [path.name]
        error = None
        try:
            await backup_copy.copy(stored.open(self._box), path, names[:-KEEP])
            log.info("backup: %s copied to %s", path.name, stored.host)
        except backup_copy.CopyError as exc:
            error = f"backup.{exc.code}"
            log.error("backup: not copied to %s (%s)", stored.host, exc)
        except Exception:
            log.exception("backup: copy failed")
            error = "backup.copy_failed"
        now = _now()
        async with self._status() as state:
            state.copy_at, state.copy_error = now, error
            if error is None:
                state.copy_good, state.copied = now, names[-KEEP:]

    async def _retry_copy(self, state: Status) -> None:
        """A target that was off for a while gets the newest backup when it is back."""
        newest = next(iter(backup.files(self._settings)), None)
        if newest is None or not state.copy_error or not state.copy_at:
            return
        if datetime.now(UTC) - datetime.fromisoformat(state.copy_at) >= RETRY:
            self._job = asyncio.create_task(self._copy(newest), name="backup-copy")

    async def _watch(self, interval: float = 20.0) -> None:
        while True:
            try:
                async with self._sessionmaker() as db:
                    plan, state = await schedule(db), await status(db)
                    zone = ZoneInfo(await pbx_timezone(db))
                slot = due(plan, state, datetime.now(UTC), zone)
                if slot and not self.running:
                    await self.begin(slot)
                elif not self.running:
                    await self._retry_copy(state)
            except (SQLAlchemyError, OSError, ValueError, AppError) as exc:
                log.error("backup schedule: %s", exc)
            await asyncio.sleep(interval)

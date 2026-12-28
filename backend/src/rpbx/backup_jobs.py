"""Backups made by the panel: one at a time in the background, on demand or by a schedule.

The pass phrase is kept encrypted in the settings, because the schedule needs it. It is never
shown again. The state of the last run is kept in the database, so it survives a restart, and a
backup that was missed while the server was off is made at the next start.
"""

import asyncio
import contextlib
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import backup
from rpbx.call_settings import pbx_timezone
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.models import AppSetting

log = logging.getLogger(__name__)

SETTINGS_KEY = "backup.settings"
KEEP = 7


@dataclass
class Schedule:
    enabled: bool = False
    time: str = "03:00"
    weekday: int | None = None  # 0 = Monday; None = every day
    since: str | None = None  # the schedule counts from here
    passphrase_enc: str | None = None


@dataclass
class Status:
    """The last run, and the last one that succeeded."""

    at: str | None = None
    ok: bool = True
    error: str | None = None
    last_good: str | None = None
    slot: str | None = None  # the last scheduled moment that was dealt with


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


class BackupJobs:
    def __init__(
        self, settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], box: SecretBox
    ) -> None:
        self._settings, self._sessionmaker, self._box = settings, sessionmaker, box
        self._loop: asyncio.Task | None = None
        self._job: asyncio.Task | None = None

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
        async with self._sessionmaker() as db:
            plan = await schedule(db)
        if not plan.passphrase_enc:
            raise AppError(422, "backup.passphrase_needed", "Set a pass phrase first")
        passphrase = self._box.decrypt(plan.passphrase_enc)
        if self.running:
            raise AppError(409, "backup.busy", "Another backup or restore is running")
        self._job = asyncio.create_task(self._run(passphrase, slot), name="backup")

    async def _run(self, passphrase: str, slot: datetime | None) -> None:
        error = None
        try:
            await backup.create(self._settings, passphrase)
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
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with contextlib.suppress(SQLAlchemyError):
            async with self._sessionmaker() as db:
                state = await status(db)
                state.at, state.ok, state.error = now, error is None, error
                state.last_good = state.last_good if error else now
                state.slot = slot.isoformat() if slot else state.slot
                await store(db, backup.STATUS_KEY, state)
                await db.commit()

    async def _watch(self, interval: float = 20.0) -> None:
        while True:
            try:
                async with self._sessionmaker() as db:
                    plan, state = await schedule(db), await status(db)
                    zone = ZoneInfo(await pbx_timezone(db))
                slot = due(plan, state, datetime.now(UTC), zone)
                if slot and not self.running:
                    await self.begin(slot)
            except (SQLAlchemyError, OSError, ValueError, AppError) as exc:
                log.error("backup schedule: %s", exc)
            await asyncio.sleep(interval)

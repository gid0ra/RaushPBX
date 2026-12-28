"""Backups in the panel (admin only: a backup holds every secret, though encrypted)."""

import asyncio
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import backup, backup_jobs
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin
from rpbx.call_settings import pbx_timezone
from rpbx.config import Settings
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User

router = APIRouter(prefix="/backups", tags=["backups"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require_admin)]
Name = Annotated[str, Path(pattern=f"^{backup.NAME.pattern}$")]


class BackupFile(BaseModel):
    name: str
    size: int
    created: datetime


class BackupsOut(BaseModel):
    available: bool = Field(description="False: deploy/prepare-host.sh has to run once")
    running: bool
    passphrase_set: bool
    enabled: bool = Field(description="Make backups by the schedule")
    time: str = Field(description="HH:MM in the time zone of the phone system")
    weekday: int | None = Field(description="0 = Monday; empty = every day")
    timezone: str
    keep: int = backup_jobs.KEEP
    last_at: datetime | None
    last_error: str | None = Field(description="Error code when the last backup failed")
    last_good: datetime | None
    free: int | None = Field(description="Free bytes on the disk with the backups")
    files: list[BackupFile]


class SettingsIn(BaseModel):
    enabled: bool
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", examples=["03:00"])
    weekday: Literal[0, 1, 2, 3, 4, 5, 6] | None = None
    passphrase: str | None = Field(
        default=None, max_length=200, description="For new backups; empty = keep the present one"
    )


def _created(name: str) -> datetime:
    return datetime.strptime(name[9:24], "%Y%m%d-%H%M%S").replace(tzinfo=UTC)


def _list(settings: Settings) -> tuple[bool, int | None, list[BackupFile]]:
    folder = settings.backup_dir
    if not folder or not os.access(folder, os.W_OK):
        return False, None, []
    found = []
    for path in backup.files(settings):
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            continue
        found.append(BackupFile(name=path.name, size=size, created=_created(path.name)))
    return True, shutil.disk_usage(folder).free, found


async def _state(request: Request, db: AsyncSession) -> BackupsOut:
    available, free, files = await asyncio.to_thread(_list, request.app.state.settings)
    plan, last = await backup_jobs.schedule(db), await backup_jobs.status(db)
    return BackupsOut(
        available=available,
        running=request.app.state.backups.running,
        passphrase_set=bool(plan.passphrase_enc),
        enabled=plan.enabled,
        time=plan.time,
        weekday=plan.weekday,
        timezone=await pbx_timezone(db),
        last_at=last.at,
        last_error=last.error,
        last_good=last.last_good,
        free=free,
        files=files,
    )


def _file(request: Request, name: str) -> FilePath:
    for path in backup.files(request.app.state.settings):
        if path.name == name:
            return path
    raise AppError(404, "backup.not_found", "No such backup")


@router.get("", response_model=BackupsOut, summary="Backups, schedule and the last result (admin)")
async def get_backups(request: Request, db: Db, _user: Admin) -> BackupsOut:
    return await _state(request, db)


@router.put("/settings", response_model=BackupsOut, summary="Schedule and pass phrase (admin)")
async def put_settings(body: SettingsIn, request: Request, db: Db, user: Admin) -> BackupsOut:
    plan = await backup_jobs.schedule(db)
    if body.passphrase:
        backup.check_passphrase(body.passphrase)
        plan.passphrase_enc = request.app.state.secret_box.encrypt(body.passphrase)
    if body.enabled and not plan.passphrase_enc:
        raise AppError(422, "backup.passphrase_needed", "Set a pass phrase first")
    if (plan.enabled, plan.time, plan.weekday) != (body.enabled, body.time, body.weekday):
        plan.since = datetime.now(UTC).isoformat()  # not at once for a moment that is over
    plan.enabled, plan.time, plan.weekday = body.enabled, body.time, body.weekday
    await backup_jobs.store(db, backup_jobs.SETTINGS_KEY, plan)
    audit(
        db,
        "backup.settings_changed",
        actor=user,
        target="backup",
        ip=client_ip(request),
        details={
            **body.model_dump(include={"enabled", "time", "weekday"}),
            "passphrase_changed": bool(body.passphrase),
        },
    )
    await db.commit()
    return await _state(request, db)


@router.post("", response_model=BackupsOut, status_code=202, summary="Make a backup now (admin)")
async def create_backup(request: Request, db: Db, user: Admin) -> BackupsOut:
    if not (await asyncio.to_thread(_list, request.app.state.settings))[0]:
        raise AppError(503, "backup.no_directory", "Run deploy/prepare-host.sh once")
    await request.app.state.backups.begin()
    audit(db, "backup.started", actor=user, target="backup", ip=client_ip(request))
    await db.commit()
    return await _state(request, db)


@router.get("/{name}", response_class=FileResponse, summary="Download a backup (admin)")
async def download(name: Name, request: Request, db: Db, user: Admin) -> FileResponse:
    path = _file(request, name)
    audit(db, "backup.downloaded", actor=user, target=name, ip=client_ip(request))
    await db.commit()
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=name,
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/{name}", status_code=204, summary="Delete a backup (admin)")
async def delete(name: Name, request: Request, db: Db, user: Admin) -> Response:
    path = _file(request, name)
    audit(db, "backup.deleted", actor=user, target=name, ip=client_ip(request))
    await db.commit()
    await asyncio.to_thread(path.unlink, missing_ok=True)
    return Response(status_code=204)

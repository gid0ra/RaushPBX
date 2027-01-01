"""Backups in the panel (admin only: a backup holds every secret, though encrypted)."""

import asyncio
import base64
import hashlib
import os
import re
import shutil
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import backup, backup_copy, backup_jobs
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.call_settings import pbx_timezone
from rpbx.config import Settings
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import CallRecording, User

router = APIRouter(prefix="/backups", tags=["backups"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require("system.backups"))]
Restorer = Annotated[User, Depends(require("backups.restore"))]
_HOST_KEY = re.compile(r"[a-z0-9@.-]{1,64} (?:[A-Za-z0-9+/]{4})+[A-Za-z0-9+/=]{0,4}")
Name = Annotated[str, Path(pattern=f"^{backup.NAME.pattern}$")]


class BackupFile(BaseModel):
    name: str
    size: int
    created: datetime


class TargetOut(BaseModel):
    kind: Literal["sftp", "smb"]
    host: str
    port: int | None
    share: str
    folder: str
    username: str
    fingerprint: str | None = Field(description="Of the confirmed SFTP host key, SHA-256")


class BackupsOut(BaseModel):
    available: bool = Field(description="False: deploy/prepare-host.sh has to run once")
    running: bool
    passphrase_set: bool
    enabled: bool = Field(description="Make backups by the schedule")
    time: str = Field(description="HH:MM in the time zone of the phone system")
    weekday: int | None = Field(description="0 = Monday; empty = every day")
    recordings: bool = Field(description="Recordings of calls are in new backups too")
    recordings_bytes: int = Field(description="About how much larger that makes each backup")
    timezone: str
    keep: int = backup_jobs.KEEP
    last_at: datetime | None
    last_error: str | None = Field(description="Error code when the last backup failed")
    last_good: datetime | None
    free: int | None = Field(description="Free bytes on the disk with the backups")
    files: list[BackupFile]
    problems: list[Literal["backup_failed", "copy_failed", "overdue"]]
    target: TargetOut | None = Field(description="Where copies go")
    restoring: bool
    restore_at: datetime | None
    restore_error: str | None = Field(description="Why the last restore changed nothing")
    copy_at: datetime | None
    copy_error: str | None
    copy_good: datetime | None


class SettingsIn(BaseModel):
    enabled: bool
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", examples=["03:00"])
    weekday: Literal[0, 1, 2, 3, 4, 5, 6] | None = None
    passphrase: str | None = Field(
        default=None, max_length=200, description="For new backups; empty = keep the present one"
    )
    recordings: bool | None = Field(
        default=None, description="Recordings of calls too; empty = no change"
    )


class HostIn(BaseModel):
    host: str = Field(max_length=253)
    port: int | None = Field(default=None, ge=1, le=65535)


class HostKeyOut(BaseModel):
    host_key: str
    fingerprint: str


class TargetIn(HostIn):
    kind: Literal["sftp", "smb"]
    share: str = Field(default="", max_length=80, description="SMB only")
    folder: str = Field(default="", max_length=1000, description="It must exist")
    username: str = Field(max_length=256)
    password: str | None = Field(
        default=None, max_length=256, description="Empty = keep it, for the same host and user"
    )
    host_key: str = Field(
        default="", max_length=4000, description="SFTP: as confirmed by the admin"
    )


class RestoreIn(BaseModel):
    passphrase: str = Field(min_length=1, max_length=200)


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
        found.append(BackupFile(name=path.name, size=size, created=backup.created(path.name)))
    return True, shutil.disk_usage(folder).free, found


async def _state(request: Request, db: AsyncSession) -> BackupsOut:
    # Before the results: a job that ends while they are read must not show old ones as final.
    jobs = request.app.state.backups
    running, restoring = jobs.running, jobs.restoring
    available, free, files = await asyncio.to_thread(_list, request.app.state.settings)
    plan, last = await backup_jobs.schedule(db), await backup_jobs.status(db)
    zone = await pbx_timezone(db)
    return BackupsOut(
        available=available,
        running=running,
        passphrase_set=bool(plan.passphrase_enc),
        enabled=plan.enabled,
        time=plan.time,
        weekday=plan.weekday,
        recordings=plan.recordings,
        recordings_bytes=int(
            await db.scalar(select(func.coalesce(func.sum(CallRecording.bytes), 0))) or 0
        ),
        timezone=zone,
        last_at=last.at,
        last_error=last.error,
        last_good=last.last_good,
        free=free,
        files=files,
        problems=backup_jobs.problems(plan, last, datetime.now(UTC), ZoneInfo(zone)),
        target=_target_out(await backup_jobs.target(db)),
        restoring=restoring,
        restore_at=last.restore_at,
        restore_error=last.restore_error,
        copy_at=last.copy_at,
        copy_error=last.copy_error,
        copy_good=last.copy_good,
    )


def _target_out(stored: backup_jobs.StoredTarget | None) -> TargetOut | None:
    if stored is None:
        return None
    data = base64.b64decode(stored.host_key.split()[1]) if stored.host_key else None
    digest = data and base64.b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return TargetOut(
        **{k: v for k, v in asdict(stored).items() if k in TargetOut.model_fields},
        fingerprint=f"SHA256:{digest}" if digest else None,
    )


def _copy_error(exc: backup_copy.CopyError) -> AppError:
    return AppError(422, f"backup.{exc.code}", "The target did not accept it")


@router.get("", response_model=BackupsOut, summary="Backups, schedule and the last result (admin)")
async def get_backups(request: Request, db: Db, _user: Admin) -> BackupsOut:
    return await _state(request, db)


@router.put("/settings", response_model=BackupsOut, summary="Schedule and pass phrase (admin)")
async def put_settings(body: SettingsIn, request: Request, db: Db, user: Admin) -> BackupsOut:
    plan = await backup_jobs.schedule(db)
    # Who chooses the pass phrase can read the next backup, with every secret in it.
    if body.passphrase:
        need(user, "backups.restore")
    if body.recordings not in (None, plan.recordings):
        need(user, "recordings.settings")
    if body.passphrase:
        backup.check_passphrase(body.passphrase)
        plan.passphrase_enc = request.app.state.secret_box.encrypt(body.passphrase)
    if body.enabled and not plan.passphrase_enc:
        raise AppError(422, "backup.passphrase_needed", "Set a pass phrase first")
    if (plan.enabled, plan.time, plan.weekday) != (body.enabled, body.time, body.weekday):
        plan.since = datetime.now(UTC).isoformat()  # not at once for a moment that is over
    plan.enabled, plan.time, plan.weekday = body.enabled, body.time, body.weekday
    if body.recordings is not None:
        plan.recordings = body.recordings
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
            "recordings": plan.recordings,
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


@router.post("/target/host-key", response_model=HostKeyOut, summary="Key of an SFTP server (admin)")
async def get_host_key(body: HostIn, _user: Admin) -> HostKeyOut:
    target = backup_copy.Target(kind="sftp", host=body.host, port=body.port, username="x")
    if field := target.problem():
        raise AppError(422, "backup.target_invalid", f"Not valid: {field}")
    try:
        return HostKeyOut(**await backup_copy.host_key(target))
    except backup_copy.CopyError as exc:
        raise _copy_error(exc) from exc


@router.put("/target", response_model=BackupsOut, summary="Where copies go; tested first (admin)")
async def put_target(body: TargetIn, request: Request, db: Db, user: Admin) -> BackupsOut:
    old, box = await backup_jobs.target(db), request.app.state.secret_box
    password = body.password
    if not password:
        # The stored password is not sent to another server than the one it was entered for.
        same = old and all(
            getattr(old, k) == getattr(body, k) for k in ("kind", "host", "port", "username")
        )
        # Another key may be another server that took the address.
        same_key = body.kind != "sftp" or (old and old.host_key == body.host_key)
        if not same or not same_key or not old.password_enc:
            raise AppError(422, "backup.password_needed", "Enter the password of the target")
        password = box.decrypt(old.password_enc)
    fields = body.model_dump(exclude={"password"})
    if body.kind == "sftp":
        fields["share"] = ""
        if not _HOST_KEY.fullmatch(body.host_key):
            raise AppError(422, "backup.host_key_needed", "Confirm the server's key first")
    else:
        fields["host_key"] = ""
    target = backup_copy.Target(**fields, password=password)
    if field := target.problem():
        raise AppError(422, "backup.target_invalid", f"Not valid: {field}")
    try:
        await backup_copy.test(target)
    except backup_copy.CopyError as exc:
        raise _copy_error(exc) from exc
    stored = backup_jobs.StoredTarget(**fields, password_enc=box.encrypt(password))
    await backup_jobs.store(db, backup_jobs.TARGET_KEY, stored)
    state = await backup_jobs.status(db)
    if old is None or (old.kind, old.host, old.share, old.folder) != (
        stored.kind, stored.host, stored.share, stored.folder
    ):  # fmt: skip
        state.copied, state.copy_good = [], None
        state.copy_at = state.copy_error = None
        await backup_jobs.store(db, backup.STATUS_KEY, state)
    audit(
        db,
        "backup.target_changed",
        actor=user,
        target="backup",
        ip=client_ip(request),
        details=body.model_dump(include={"kind", "host", "port", "share", "folder", "username"}),
    )
    await db.commit()
    return await _state(request, db)


@router.delete("/target", response_model=BackupsOut, summary="Make no more copies (admin)")
async def delete_target(request: Request, db: Db, user: Admin) -> BackupsOut:
    await backup_jobs.store(db, backup_jobs.TARGET_KEY, backup_jobs.StoredTarget())
    state = await backup_jobs.status(db)
    state.copied = []
    state.copy_at = state.copy_error = state.copy_good = None
    await backup_jobs.store(db, backup.STATUS_KEY, state)
    audit(db, "backup.target_removed", actor=user, target="backup", ip=client_ip(request))
    await db.commit()
    return await _state(request, db)


@router.post("/upload", response_model=BackupsOut, summary="Bring in a backup file (admin)")
async def upload(
    request: Request, db: Db, user: Admin, name: Annotated[str, Query(max_length=255)] = ""
) -> BackupsOut:
    """The body is the file itself."""
    path = await backup.receive(request.app.state.settings, name, request.stream())
    audit(db, "backup.uploaded", actor=user, target=path.name, ip=client_ip(request))
    await db.commit()
    return await _state(request, db)


@router.post(
    "/{name}/restore",
    response_model=BackupsOut,
    status_code=202,
    summary="Replace everything with this backup (admin)",
)
async def restore(
    name: Name, body: RestoreIn, request: Request, db: Db, user: Restorer
) -> BackupsOut:
    """Makes a backup of the present state first. Everybody is signed out when it is done."""
    path = backup.find(request.app.state.settings, name)
    audit(db, "backup.restore_started", actor=user, target=name, ip=client_ip(request))
    await db.commit()
    jobs = request.app.state.backups
    await jobs.begin_restore(path, body.passphrase, user.username, new_device=False)
    return await _state(request, db)


@router.get("/{name}", response_class=FileResponse, summary="Download a backup (admin)")
async def download(name: Name, request: Request, db: Db, user: Admin) -> FileResponse:
    path = backup.find(request.app.state.settings, name)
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
    path = backup.find(request.app.state.settings, name)
    audit(db, "backup.deleted", actor=user, target=name, ip=client_ip(request))
    await db.commit()
    await asyncio.to_thread(path.unlink, missing_ok=True)
    return Response(status_code=204)

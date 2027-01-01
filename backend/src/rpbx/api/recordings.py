"""Recordings of calls: settings, listen, download, delete. Each has a permission of its own, only
admins have them, and every use is written to the audit log."""

import contextlib
import io
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import call_recordings as rec
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import CallRecording, User
from rpbx.report_slots import in_thread

router = APIRouter(prefix="/recordings", tags=["recordings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require("recordings.settings"))]
Listener = Annotated[User, Depends(require("recordings.listen"))]
Downloader = Annotated[User, Depends(require("recordings.download"))]
Deleter = Annotated[User, Depends(require("recordings.delete"))]
Id = Annotated[int, PathParam(ge=1, le=2_147_483_647)]
LISTEN_DEDUP_SECONDS = 600
PRIVATE = {"Cache-Control": "private, no-store"}


class RecordingPart(BaseModel):
    at: int = Field(description="Milliseconds after the start of the recording")
    ms: int | None = Field(default=None, description="Length; empty for a silent part")
    who: list[str] = Field(default=[], description="Extensions or trunks that talked")
    never: str | None = Field(
        default=None,
        description='Nothing is recorded from here on, because of this extension (or "queue")',
    )


class RecordingOut(BaseModel):
    id: int
    started_at: datetime
    duration_ms: int
    state: Literal["ready", "incomplete", "silent"]
    parts: list[RecordingPart]
    sides: list[str] = Field(description="Who speaks in each of the separate files")
    bytes: int

    model_config = {"from_attributes": True}


class RecordingDetail(RecordingOut):
    peaks: list[list[int]] = Field(
        description="For each side how loud it is (0 to 100), in equal pieces of the recording"
    )


class RecordingSettingsIn(BaseModel):
    all: bool = Field(description="Record all calls, except where a rule says otherwise")
    keep_days: int = Field(description="Never longer than the call records are kept")
    max_gb: int = Field(description="When it is reached, no new recording begins; calls go on")
    law_confirmed: bool = Field(
        default=False, description="Needed to switch recording of all calls on"
    )


class RecordingSettingsOut(BaseModel):
    all: bool
    keep_days: int
    max_gb: int
    level: rec.Level = Field(
        description="ok; near: over 80 % of the limit; limit, disk: nothing new is recorded; "
        "unavailable: no folder for recordings"
    )
    used_bytes: int
    free_bytes: int | None
    waiting: int = Field(description="Files of calls that are not finished yet")


def _folders(request: Request) -> rec.Folders | None:
    directory = request.app.state.settings.recordings_dir
    return rec.Folders(directory) if directory else None


async def _out(request: Request, db: AsyncSession) -> RecordingSettingsOut:
    now = await rec.load_settings(db)
    room = await rec.room(db, _folders(request))
    return RecordingSettingsOut(
        all=now.all,
        keep_days=now.keep_days,
        max_gb=now.max_gb,
        level=room.level,
        used_bytes=room.used,
        free_bytes=room.free,
        waiting=room.waiting,
    )


@router.get("/settings", response_model=RecordingSettingsOut, summary="Recording of calls (admin)")
async def get_settings(request: Request, db: Db, _user: Admin) -> RecordingSettingsOut:
    return await _out(request, db)


@router.put(
    "/settings", response_model=RecordingSettingsOut, summary="Change recording of calls (admin)"
)
async def put_settings(
    body: RecordingSettingsIn, request: Request, db: Db, user: Admin
) -> RecordingSettingsOut:
    old = await rec.load_settings(db)
    new = rec.RecordingSettings(body.all, body.keep_days, body.max_gb)
    if new.all and not old.all and not body.law_confirmed:
        raise AppError(
            422, "recording.law_not_confirmed", "Confirm that recording calls is lawful here"
        )
    if new != old:
        await rec.store_settings(db, new)
        changes = {
            key: {"from": getattr(old, key), "to": getattr(new, key)}
            for key in ("all", "keep_days", "max_gb")
            if getattr(old, key) != getattr(new, key)
        }
        audit(db, "settings.update", actor=user, target="recording", ip=client_ip(request),
              details=changes)  # fmt: skip
        await db.commit()
        request_apply(request)
    return await _out(request, db)


async def _get(db: AsyncSession, recording_id: int) -> CallRecording:
    row = await db.get(CallRecording, recording_id)
    if row is None:
        raise AppError(404, "recording.not_found", "This recording does not exist")
    return row


def _files(request: Request, row: CallRecording) -> Path:
    folders = _folders(request)
    if row.folder and folders:
        with contextlib.suppress(OSError):
            path = folders.files(row.folder)
            if (path / "mix.ogg").is_file():
                return path
    raise AppError(404, "recording.no_audio", "There is no audio for this recording")


def _audit(
    db: AsyncSession, request: Request, user: User, action: str, row: CallRecording, **more
) -> None:
    talked = {who for part in row.parts for who in part.get("who", ())}
    audit(
        db,
        f"recording.{action}",
        actor=user,
        target=f"recording:{row.id}",
        ip=client_ip(request),
        details={"call": row.started_at.isoformat(timespec="seconds"), "who": sorted(talked)}
        | more,
    )


@router.get("/{recording_id}", response_model=RecordingDetail, summary="One recording (admin)")
async def detail(recording_id: Id, db: Db, _user: Listener) -> CallRecording:
    return await _get(db, recording_id)


@router.get(
    "/{recording_id}/audio",
    response_class=FileResponse,
    summary="Listen: all sides together (audited)",
    responses={200: {"content": {"audio/ogg": {}}}},
)
async def listen(recording_id: Id, request: Request, db: Db, user: Listener) -> FileResponse:
    row = await _get(db, recording_id)
    path = _files(request, row) / "mix.ogg"
    # The browser fetches one listen in pieces: written once per user and recording in 10 minutes,
    # and the marker only after the audit row is committed (see rpbx.api.voicemail).
    redis = request.app.state.redis
    key = f"rpbx:recording-listen:{user.id}:{row.id}"
    if not await redis.exists(key):
        _audit(db, request, user, "listen", row)
        await db.commit()
        await redis.set(key, "1", ex=LISTEN_DEDUP_SECONDS)
    return FileResponse(path, media_type="audio/ogg", headers=PRIVATE)


def _zip(path: Path, sides: list[str], name: str) -> io.BytesIO:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as file:
        for n, who in enumerate(sides, 1):
            file.write(path / f"side-{n}.ogg", f"{name}-{n}-{who}.ogg")
    out.seek(0)
    return out


@router.get(
    "/{recording_id}/download",
    response_class=Response,
    summary="Download: one file with all sides, or a ZIP file with one for each (audited)",
    responses={200: {"content": {"audio/ogg": {}, "application/zip": {}}}},
)
async def download(
    recording_id: Id,
    request: Request,
    db: Db,
    user: Downloader,
    sides: Literal["mixed", "separate"] = "mixed",
) -> Response:
    row = await _get(db, recording_id)
    path = _files(request, row)
    name = f"call-{row.started_at:%Y%m%d-%H%M%S}-{row.id}"
    _audit(db, request, user, "download", row, sides=sides)
    await db.commit()
    if sides == "mixed":
        return FileResponse(
            path / "mix.ogg", media_type="audio/ogg", filename=f"{name}.ogg", headers=PRIVATE
        )
    try:
        file = await in_thread(_zip, path, list(row.sides), name)
    except FileNotFoundError as exc:
        raise AppError(404, "recording.no_audio", "A file of this recording is missing") from exc
    return StreamingResponse(
        file,
        media_type="application/zip",
        headers=PRIVATE | {"Content-Disposition": f'attachment; filename="{name}.zip"'},
    )


@router.delete(
    "/{recording_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the recording of a call, not its call record (audited)",
)
async def delete_recording(recording_id: Id, request: Request, db: Db, user: Deleter) -> Response:
    row = await _get(db, recording_id)
    if folders := _folders(request):
        await rec.remove_files(folders, row.folder)
    _audit(db, request, user, "delete", row)
    await db.delete(row)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

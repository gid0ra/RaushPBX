"""Sound library for voice menus (admin manages, operator reads and listens)."""

import tempfile
from datetime import datetime
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Path, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import callers, sounds
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.menus import menus_using_sound
from rpbx.models import Sound, User

router = APIRouter(prefix="/sounds", tags=["sounds"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("sounds.view"))]
Admin = Annotated[User, Depends(require("sounds.manage"))]
SoundId = Annotated[int, Path(ge=1, le=999_999_999)]


class SoundIn(BaseModel):
    label: str = Field(max_length=200)


class SoundOut(BaseModel):
    id: int
    label: str
    duration_ms: int | None = Field(description="Length; null while there is no audio yet")
    source: Literal["upload", "phone"] | None
    version: int = Field(description="Changes with every new audio")
    asterisk_name: str = Field(description="Name for Playback() in the dialplan")
    updated_at: datetime


class RecordIn(BaseModel):
    extension: str = Field(pattern=r"^[0-9]{1,8}$")


class RecordingOut(BaseModel):
    sound_id: int
    extension: str
    until: datetime

    @classmethod
    def of(cls, rec: sounds.Recording) -> "RecordingOut":
        # The token stays on the server: it only links the recorded file to this arming.
        return cls(sound_id=rec.sound_id, extension=rec.extension, until=rec.until)


def _out(s: Sound) -> SoundOut:
    return SoundOut(
        id=s.id,
        label=s.label,
        duration_ms=s.duration_ms,
        source=s.source,  # type: ignore[arg-type]
        version=s.version,
        asterisk_name=sounds.asterisk_name(s.id),
        updated_at=s.updated_at,
    )


def _sounds_dir(request: Request) -> FilePath:
    directory = request.app.state.settings.sounds_dir
    if not directory:
        raise AppError(503, "sound.storage_off", "Sound storage is not configured")
    return FilePath(directory)


async def _get(db: AsyncSession, sound_id: int) -> Sound:
    sound = await db.get(Sound, sound_id)
    if sound is None:
        raise AppError(404, "sound.not_found", f"Sound {sound_id} not found")
    return sound


@router.get("", response_model=list[SoundOut], summary="List sounds")
async def list_sounds(db: Db, _user: Viewer) -> list[SoundOut]:
    rows = await db.scalars(select(Sound).order_by(Sound.label, Sound.id))
    return [_out(s) for s in rows]


@router.post(
    "",
    response_model=SoundOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a sound (admin); upload or record its audio next",
)
async def create_sound(body: SoundIn, request: Request, db: Db, user: Admin) -> SoundOut:
    sound = Sound(label=sounds.validate_label(body.label))
    db.add(sound)
    await db.flush()
    audit(db, "sound.create", actor=user, target=f"sound:{sound.id}", ip=client_ip(request),
          details={"label": sound.label})  # fmt: skip
    await db.commit()
    await db.refresh(sound)
    return _out(sound)


@router.get(
    "/recording",
    response_model=RecordingOut | None,
    summary="The sound armed for recording by phone (*77), or null",
)
async def get_recording(db: Db, _user: Viewer) -> RecordingOut | None:
    rec = await sounds.current_recording(db)
    return RecordingOut.of(rec) if rec and not rec.pending else None


@router.delete(
    "/recording",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Stop waiting for a recording by phone (admin)",
)
async def stop_recording(request: Request, db: Db, user: Admin) -> Response:
    if await sounds.disarm_recording(db):
        audit(db, "sound.record_stop", actor=user, target="sounds", ip=client_ip(request))
        await db.commit()
        request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{sound_id}", response_model=SoundOut, summary="One sound")
async def get_sound(sound_id: SoundId, db: Db, _user: Viewer) -> SoundOut:
    return _out(await _get(db, sound_id))


@router.patch("/{sound_id}", response_model=SoundOut, summary="Rename a sound (admin)")
async def rename_sound(
    sound_id: SoundId, body: SoundIn, request: Request, db: Db, user: Admin
) -> SoundOut:
    sound = await _get(db, sound_id)
    label = sounds.validate_label(body.label)
    if label != sound.label:
        audit(db, "sound.update", actor=user, target=f"sound:{sound.id}", ip=client_ip(request),
              details={"label": {"from": sound.label, "to": label}})  # fmt: skip
        sound.label = label
        await db.commit()
        await db.refresh(sound)
    return _out(sound)


@router.delete(
    "/{sound_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a sound (admin)"
)
async def delete_sound(sound_id: SoundId, request: Request, db: Db, user: Admin) -> Response:
    sound = await _get(db, sound_id)
    users = [f"voice menu {m}" for m in await menus_using_sound(db, sound.id)]
    users += await callers.using(db, "sound", str(sound.id))
    if users:
        raise AppError(409, "sound.in_use", f"This sound is used by {', '.join(users)}")
    rec = await sounds.current_recording(db)
    disarmed = rec is not None and rec.sound_id == sound.id and await sounds.disarm_recording(db)
    audit(db, "sound.delete", actor=user, target=f"sound:{sound.id}", ip=client_ip(request),
          details={"label": sound.label})  # fmt: skip
    await db.delete(sound)
    await db.commit()
    if request.app.state.settings.sounds_dir:
        sounds.delete_files(FilePath(request.app.state.settings.sounds_dir), sound_id)
    if disarmed:
        request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/{sound_id}/audio",
    response_model=SoundOut,
    summary="Upload the audio of a sound (admin): WAV, MP3, OGG, M4A or FLAC, at most 10 MB "
    "and 5 minutes",
)
async def upload_audio(
    sound_id: SoundId,
    request: Request,
    db: Db,
    user: Admin,
    file: Annotated[UploadFile, File(description="Audio file")],
) -> SoundOut:
    directory = _sounds_dir(request)
    sound = await _get(db, sound_id)
    data = await file.read(sounds.MAX_UPLOAD_BYTES + 1)
    if len(data) > sounds.MAX_UPLOAD_BYTES:
        raise AppError(413, "sound.too_large", "The file is larger than 10 MB")
    fmt = sounds.detect_format(data[:16])
    with tempfile.NamedTemporaryFile(prefix="rpbx-upload-") as tmp:
        tmp.write(data)
        tmp.flush()
        duration = await sounds.convert(FilePath(tmp.name), fmt, directory, sound.id)
    sound.duration_ms = duration
    sound.source = "upload"
    sound.version += 1
    audit(db, "sound.upload", actor=user, target=f"sound:{sound.id}", ip=client_ip(request),
          details={"bytes": len(data), "format": fmt, "duration_ms": duration})  # fmt: skip
    await db.commit()
    await db.refresh(sound)
    return _out(sound)


@router.get(
    "/{sound_id}/audio",
    response_class=FileResponse,
    summary="The audio for the browser (16 kHz WAV)",
    responses={200: {"content": {"audio/wav": {}}}},
)
async def get_audio(sound_id: SoundId, request: Request, db: Db, _user: Viewer) -> FileResponse:
    directory = _sounds_dir(request)
    sound = await _get(db, sound_id)
    path = sounds.file_paths(directory, sound.id)[1]
    if sound.duration_ms is None or not path.is_file():
        raise AppError(404, "sound.no_audio", "This sound has no audio yet")
    return FileResponse(
        path,
        media_type="audio/wav",
        # The panel asks with ?v=<version>, so a cached copy is always the current audio.
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.put(
    "/{sound_id}/recording",
    response_model=RecordingOut,
    summary="Record this sound by phone (admin): the extension dials *77 within 10 minutes",
)
async def start_recording(
    sound_id: SoundId, body: RecordIn, request: Request, db: Db, user: Admin
) -> RecordingOut:
    _sounds_dir(request)
    sound = await _get(db, sound_id)
    rec = await sounds.arm_recording(db, sound.id, body.extension)
    audit(db, "sound.record_start", actor=user, target=f"sound:{sound.id}",
          ip=client_ip(request), details={"extension": body.extension})  # fmt: skip
    await db.commit()
    request_apply(request)
    return RecordingOut.of(rec)

"""Hold music (admin manages, operator reads and listens)."""

import tempfile
from pathlib import Path as FilePath
from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import music, ready_music, sounds
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import AppSetting, Music, MusicTrack, User

router = APIRouter(prefix="/music", tags=["music"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("sounds.view"))]
# A queue chooses its music from the same list.
ListViewer = Annotated[User, Depends(require("sounds.view", "queues.view"))]
Admin = Annotated[User, Depends(require("sounds.manage"))]
Id = Annotated[int, Path(ge=1, le=999_999_999)]


class MusicIn(BaseModel):
    name: str = Field(max_length=200)


class MusicChange(BaseModel):
    """Only the fields sent are changed."""

    name: str | None = Field(default=None, max_length=200)
    shuffle: bool | None = Field(default=None, description="Mixed order instead of the list's")
    tracks: list[int] | None = Field(
        default=None, max_length=music.MAX_TRACKS, description="All track ids in the new order"
    )


class TrackIn(BaseModel):
    label: str = Field(max_length=200)


class TrackOut(BaseModel):
    id: int
    label: str
    duration_ms: int
    bytes: int


class Ready(BaseModel):
    """Music that is part of RaushPBX: it can be chosen, not changed."""

    names: dict[str, str] = Field(description="Name by panel language")
    duration_ms: int


class MusicOut(BaseModel):
    id: int
    name: str
    shuffle: bool
    tracks: list[TrackOut]
    queues: list[str] = Field(description="Queues that play it")
    hold: bool = Field(description="Played to calls on hold")
    ready: Ready | None = Field(default=None, description="Only for ready-made music")


class Library(BaseModel):
    music: list[MusicOut]
    hold_music_id: int | None = Field(description="For calls on hold; null: the standard music")
    new_queue_music_id: int | None = Field(description="What a new queue begins with")
    used_bytes: int = Field(description="Without the ready-made music")
    max_bytes: int


class HoldIn(BaseModel):
    music_id: int | None = Field(ge=1, le=999_999_999, description="null: the standard music")


def _sounds_dir(request: Request) -> FilePath:
    directory = request.app.state.settings.sounds_dir
    if not directory:
        raise AppError(503, "sound.storage_off", "Sound storage is not configured")
    return FilePath(directory)


def _tunes(request: Request) -> tuple[ready_music.Tune, ...]:
    return ready_music.installed(request.app.state.settings.music_dir)


def _out(
    m: Music, queues: dict[int, list[str]], hold: int | None, tune: ready_music.Tune | None = None
) -> MusicOut:
    return MusicOut(
        id=m.id,
        name=m.name,
        shuffle=m.shuffle,
        tracks=[
            TrackOut(id=t.id, label=t.label, duration_ms=t.duration_ms, bytes=t.bytes)
            for t in m.tracks
        ],
        queues=queues.get(m.id, []),
        hold=m.id == hold,
        ready=Ready(names=tune.names, duration_ms=tune.duration_ms) if tune else None,
    )


async def _one(db: AsyncSession, music_id: int) -> MusicOut:
    return _out(
        await _get(db, music_id, fresh=True),
        await music.queues_using(db),
        await music.hold_music(db),
    )


async def _get(
    db: AsyncSession, music_id: int, *, lock: bool = False, fresh: bool = False
) -> Music:
    """``lock``: until the end of the transaction nobody else changes or chooses it."""
    query = select(Music).where(Music.id == music_id)
    if lock:
        query = query.with_for_update()
    found = await db.scalar(query.execution_options(populate_existing=lock or fresh))
    if found is None:
        raise AppError(404, "music.not_found", f"Music {music_id} not found")
    if found.ready:
        raise AppError(409, "music.ready", "Ready-made music cannot be changed or deleted")
    return found


def _track(m: Music, track_id: int) -> MusicTrack:
    for t in m.tracks:
        if t.id == track_id:
            return t
    raise AppError(404, "music.track_not_found", f"Track {track_id} not found")


async def _refuse_in_use(db: AsyncSession, music_id: int) -> None:
    users = [f"queue {n}" for n in (await music.queues_using(db)).get(music_id, [])]
    if await music.hold_music(db) == music_id:
        users.append("calls on hold")
    if users:
        raise AppError(409, "music.in_use", f"This music is used by {', '.join(users)}")


@router.get("", response_model=Library, summary="Hold music, where it is used, and the space used")
async def list_music(request: Request, db: Db, _user: ListViewer) -> Library:
    queues, hold = await music.queues_using(db), await music.hold_music(db)
    tunes = _tunes(request)
    rows = list(await db.scalars(select(Music).order_by(Music.name, Music.id)))
    ready = {m.ready: m for m in rows if m.ready}
    return Library(
        # First the own music, then the ready-made in the order of its description.
        music=[_out(m, queues, hold) for m in rows if not m.ready]
        + [_out(ready[t.id], queues, hold, t) for t in tunes if t.id in ready],
        hold_music_id=hold,
        new_queue_music_id=await ready_music.for_new_queue(db, tunes),
        used_bytes=await music.used_bytes(db),
        max_bytes=music.MAX_LIBRARY_BYTES,
    )


@router.post(
    "",
    response_model=MusicOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add music (admin); upload its tracks next",
)
async def create_music(body: MusicIn, request: Request, db: Db, user: Admin) -> MusicOut:
    row = Music(name=sounds.validate_label(body.name))
    db.add(row)
    await db.flush()
    audit(db, "music.create", actor=user, target=f"music:{row.id}", ip=client_ip(request),
          details={"name": row.name})  # fmt: skip
    await db.commit()
    return await _one(db, row.id)


@router.put("/hold", response_model=Library, summary="Music for calls on hold (admin)")
async def set_hold(body: HoldIn, request: Request, db: Db, user: Admin) -> Library:
    old = await music.hold_music(db)
    new = await music.choose(db, body.music_id, [t.id for t in _tunes(request)])
    if new != old:
        row = await db.get(AppSetting, music.HOLD_KEY)
        if row is None:
            db.add(AppSetting(key=music.HOLD_KEY, value=new))
        elif new is None:
            await db.delete(row)
        else:
            row.value = new
        audit(db, "music.hold", actor=user, target="music", ip=client_ip(request),
              details={"from": old, "to": new})  # fmt: skip
        await db.commit()
        request_apply(request)
    return await list_music(request, db, user)


@router.patch(
    "/{music_id}", response_model=MusicOut, summary="Change name, order or shuffle (admin)"
)
async def change_music(
    music_id: Id, body: MusicChange, request: Request, db: Db, user: Admin
) -> MusicOut:
    row = await _get(db, music_id, lock=True)
    changes: dict[str, dict] = {}
    if body.name is not None:
        name = sounds.validate_label(body.name)
        if name != row.name:
            changes["name"] = {"from": row.name, "to": name}
            row.name = name
    if body.shuffle is not None and body.shuffle != row.shuffle:
        changes["shuffle"] = {"from": row.shuffle, "to": body.shuffle}
        row.shuffle = body.shuffle
    if body.tracks is not None:
        before = [t.id for t in row.tracks]
        if sorted(body.tracks) != sorted(before):
            raise AppError(409, "music.tracks_changed", "The tracks have changed meanwhile")
        if body.tracks != before:
            changes["tracks"] = {"from": before, "to": body.tracks}
            for t in row.tracks:
                t.position = body.tracks.index(t.id) + 1
    if changes:
        audit(db, "music.update", actor=user, target=f"music:{music_id}", ip=client_ip(request),
              details=changes)  # fmt: skip
        await db.commit()
        request_apply(request)
    return await _one(db, music_id)


@router.delete(
    "/{music_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete music (admin); refused while a queue or calls on hold play it",
)
async def delete_music(music_id: Id, request: Request, db: Db, user: Admin) -> Response:
    directory = _sounds_dir(request)
    row = await _get(db, music_id, lock=True)
    await _refuse_in_use(db, music_id)
    files = [t.file for t in row.tracks]
    audit(db, "music.delete", actor=user, target=f"music:{music_id}", ip=client_ip(request),
          details={"name": row.name, "tracks": len(files)})  # fmt: skip
    music.release_files(directory, files)
    await db.delete(row)
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{music_id}/tracks",
    response_model=MusicOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a track (admin): WAV, MP3, OGG, M4A or FLAC, at most 20 MB and 10 minutes",
)
async def add_track(
    music_id: Id,
    request: Request,
    db: Db,
    user: Admin,
    file: Annotated[UploadFile, File(description="Audio file")],
) -> MusicOut:
    directory = _sounds_dir(request)
    await _get(db, music_id)
    await music.check_room(db, music_id)
    await db.commit()  # converting takes a while: hold no lock meanwhile
    data = await file.read(music.MAX_UPLOAD_BYTES + 1)
    if len(data) > music.MAX_UPLOAD_BYTES:
        raise AppError(413, "music.too_large", "The file is larger than 20 MB")
    fmt = sounds.detect_format(data[:16])
    with tempfile.NamedTemporaryFile(prefix="rpbx-upload-") as tmp:
        tmp.write(data)
        tmp.flush()
        name, duration, size = await music.convert(FilePath(tmp.name), fmt, directory)
    try:
        await _get(db, music_id, lock=True)  # may be gone by now
        position = await music.check_room(db, music_id, size)
        track = MusicTrack(
            music_id=music_id,
            position=position,
            label=music.track_label(file.filename or ""),
            file=name,
            duration_ms=duration,
            bytes=size,
        )
        db.add(track)
        await db.flush()
        audit(db, "music.track_add", actor=user, target=f"music:{music_id}",
              ip=client_ip(request), details={"track": track.id, "label": track.label,
              "bytes": len(data), "format": fmt, "duration_ms": duration})  # fmt: skip
        await db.commit()
    except BaseException:
        music.file_path(directory, name).unlink(missing_ok=True)
        raise
    request_apply(request)
    return await _one(db, music_id)


@router.patch(
    "/{music_id}/tracks/{track_id}", response_model=MusicOut, summary="Rename a track (admin)"
)
async def rename_track(
    music_id: Id, track_id: Id, body: TrackIn, request: Request, db: Db, user: Admin
) -> MusicOut:
    track = _track(await _get(db, music_id, lock=True), track_id)
    label = sounds.validate_label(body.label)
    if label != track.label:
        audit(db, "music.track_update", actor=user, target=f"music:{music_id}",
              ip=client_ip(request), details={"track": track_id,
              "label": {"from": track.label, "to": label}})  # fmt: skip
        track.label = label
        await db.commit()
    return await _one(db, music_id)


@router.delete(
    "/{music_id}/tracks/{track_id}",
    response_model=MusicOut,
    summary="Remove a track (admin); refused for the last one of music in use",
)
async def remove_track(
    music_id: Id, track_id: Id, request: Request, db: Db, user: Admin
) -> MusicOut:
    directory = _sounds_dir(request)
    row = await _get(db, music_id, lock=True)
    track = _track(row, track_id)
    if len(row.tracks) == 1:
        await _refuse_in_use(db, music_id)
    audit(db, "music.track_delete", actor=user, target=f"music:{music_id}",
          ip=client_ip(request), details={"track": track_id, "label": track.label})  # fmt: skip
    music.release_files(directory, [track.file])
    await db.delete(track)
    await db.commit()
    request_apply(request)
    return await _one(db, music_id)


@router.get(
    "/{music_id}/audio",
    response_class=FileResponse,
    summary="Ready-made music as callers hear it (8 kHz WAV)",
    responses={200: {"content": {"audio/wav": {}}}},
)
async def get_ready_audio(music_id: Id, request: Request, db: Db, _user: Viewer) -> FileResponse:
    wanted = await db.scalar(select(Music.ready).where(Music.id == music_id))
    tune = next((t for t in _tunes(request) if t.id == wanted), None)
    if tune is None:
        raise AppError(404, "music.not_found", f"Ready-made music {music_id} not found")
    headers = {"Cache-Control": "private, no-cache"}  # an update can bring another one
    return FileResponse(tune.path, media_type="audio/wav", headers=headers)


@router.get(
    "/{music_id}/tracks/{track_id}/audio",
    response_class=FileResponse,
    summary="A track as callers hear it (8 kHz WAV)",
    responses={200: {"content": {"audio/wav": {}}}},
)
async def get_track_audio(
    music_id: Id, track_id: Id, request: Request, db: Db, _user: Viewer
) -> FileResponse:
    directory = _sounds_dir(request)
    track = _track(await _get(db, music_id), track_id)
    path = music.file_path(directory, track.file)
    if not path.is_file():
        raise AppError(404, "sound.no_audio", "The file of this track is missing")
    # The file of a track never changes.
    headers = {"Cache-Control": "private, max-age=86400"}
    return FileResponse(path, media_type="audio/wav", headers=headers)

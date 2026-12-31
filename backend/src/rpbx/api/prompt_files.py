"""The list of system prompts: listen, replace one, go back (rpbx.prompt_files). Admin only.

A prompt is named by its number on the recording sheet, never by a file name."""

import asyncio
import tempfile
from datetime import datetime
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import excel, networks, prompt_files, sounds, voices
from rpbx.api import prompts
from rpbx.api.asterisk import request_apply
from rpbx.api.reports import excel_response
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User

router = APIRouter(prefix="/prompts", tags=["prompts"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require("sounds.manage"))]
VoiceId = Annotated[str, Path(max_length=64)]
Number = Annotated[int, Path(ge=1, le=9999)]
Token = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
State = Literal["default", "replaced", "waiting", "missing"]


class PromptOut(BaseModel):
    no: int = Field(description="Row of the recording sheet; always the same prompt")
    name: str = Field(description="File name in Asterisk")
    area: str = Field(description="Where it is heard")
    tone: str = Field(description="How to say it")
    text: str = Field(description="The words to say")
    piece: bool = Field(description="Part of a sentence that is put together")
    state: State = Field(
        description="waiting: replaced, but used only when all pieces are; missing: English plays"
    )
    can_go_back: bool = Field(description="There is a previous version")
    has_audio: bool


class PromptListOut(BaseModel):
    voice: str
    language: str
    percent: int = Field(description="Prompts with a file, of the package or of the admin")
    pieces: int = Field(description="Prompts that are pieces of sentences")
    pieces_missing: int = Field(description="Pieces without an own file")
    prompts: list[PromptOut]


class ReportOut(BaseModel):
    duration_ms: int
    level_db: float = Field(description="Loudness of the words, dB below full scale")
    problems: list[str]


class PendingOut(BaseModel):
    token: str
    before: ReportOut = Field(description="As uploaded")
    after: ReportOut = Field(description="Prepared: same loudness, no silence at the ends")


class ConfirmIn(BaseModel):
    prepared: bool = Field(description="Use the prepared sound, not the one as uploaded")


class RecordIn(BaseModel):
    extension: str = Field(pattern=r"^[0-9]{1,8}$")


class ExpectedOut(BaseModel):
    token: str
    extension: str
    until: datetime = Field(description="*77 records this prompt until then")


def sounds_directory(request: Request) -> FilePath:
    directory = request.app.state.settings.sounds_dir
    if not directory:
        raise AppError(503, "sound.storage_off", "Sound storage is not configured")
    return FilePath(directory)


def _prompt(voice: voices.Voice, no: int) -> prompt_files.Prompt:
    found = next((p for p in prompt_files.listed(voice.language) if p.no == no), None)
    if found is None:
        raise AppError(404, "prompts.unknown", "There is no such prompt in this language")
    return found


def _default(request: Request, voice: voices.Voice, name: str) -> FilePath | None:
    if voice.folder:
        path = voice.path(name) if name in voice.files else None
    else:
        folder = FilePath(request.app.state.settings.voices_dir, voices.ENGLISH_FOLDER)
        path = folder / f"{name}.ulaw"
    return path if path is not None and path.is_file() else None


def _list(request: Request, voice: voices.Voice) -> PromptListOut:
    directory = sounds_directory(request)
    own = prompt_files.own_files(directory, voice.id)
    previous = prompt_files.own_files(directory, voice.id, "previous")
    listed = prompt_files.listed(voice.language)
    pieces, missing = voices.own_pieces_missing(voice, own, [p.name for p in listed])
    out = []
    for p in listed:
        piece = voices.is_piece(p.name)
        default = _default(request, voice, p.name) is not None
        # Asterisk has all English prompts, also when this image has no copy to listen to.
        there = default or voice.folder is None
        state: State = "default" if there else "missing"
        if p.name in own:
            state = "waiting" if piece and missing else "replaced"
        out.append(
            PromptOut(
                no=p.no,
                name=p.name,
                area=p.area,
                tone=p.tone,
                text=p.texts[voice.language],
                piece=piece,
                state=state,
                can_go_back=p.name in own or p.name in previous,
                has_audio=p.name in own or default,
            )
        )
    have = sum(p.state != "missing" for p in out)
    return PromptListOut(
        voice=voice.id,
        language=voice.language,
        percent=100 * have // len(out) if out else 100,
        pieces=len(pieces),
        pieces_missing=len(missing),
        prompts=out,
    )


def _wav(data: bytes) -> Response:
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.get("/files/{voice}", summary="All prompts of a voice, with the words to say (admin)")
async def list_prompts(voice: VoiceId, request: Request, _user: Admin) -> PromptListOut:
    found = prompts.find(request.app.state.settings, voice)
    return await asyncio.to_thread(_list, request, found)


@router.get("/files/{voice}/sheet.xlsx", summary="Recording sheet for a speaker, as Excel (admin)")
async def recording_sheet(
    voice: VoiceId,
    request: Request,
    _user: Admin,
    lang: Annotated[Literal["en", "fa"], Query(description="Language of the headings")] = "en",
    missing: Annotated[bool, Query(description="Only prompts without a sound")] = False,
) -> StreamingResponse:
    found = prompts.find(request.app.state.settings, voice)
    shown = await asyncio.to_thread(_list, request, found)
    rows = [
        excel.SheetPrompt(p.no, p.name, p.text, p.tone, p.area)
        for p in shown.prompts
        if not missing or p.state == "missing"
    ]
    file = await asyncio.to_thread(excel.recording_sheet, rows, lang)
    return excel_response(file, f"recording-sheet-{found.language}.xlsx")


@router.get(
    "/files/{voice}/{no}/audio/{version}",
    summary="Listen to a prompt (admin): the one in use, the previous one or the default (WAV)",
)
async def prompt_audio(
    voice: VoiceId,
    no: Number,
    version: Literal["current", "previous", "default"],
    request: Request,
    _user: Admin,
) -> Response:
    found = prompts.find(request.app.state.settings, voice)
    name = _prompt(found, no).name
    path = None
    if version != "default":
        path = prompt_files.own_files(sounds_directory(request), found.id, version).get(name)
    path = path or _default(request, found, name)
    if path is None:
        raise AppError(404, "prompts.no_audio", "There is no sound for this prompt")
    data = await asyncio.to_thread(path.read_bytes)
    return _wav(voices.ulaw_as_wav(data) if path.suffix == ".ulaw" else data)


@router.post(
    "/files/{voice}/{no}/upload",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a new sound for a prompt (admin); it is used after it is confirmed",
)
async def upload(
    voice: VoiceId,
    no: Number,
    request: Request,
    _user: Admin,
    file: Annotated[UploadFile, File(description="Audio file, at most 10 MB and 60 seconds")],
) -> PendingOut:
    directory = sounds_directory(request)
    found = prompts.find(request.app.state.settings, voice)
    name = _prompt(found, no).name
    data = await file.read(prompt_files.MAX_UPLOAD_BYTES + 1)
    if len(data) > prompt_files.MAX_UPLOAD_BYTES:
        raise AppError(413, "sound.too_large", "The file is larger than 10 MB")
    fmt = sounds.detect_named(data[:16], file.filename or "")
    default = _default(request, found, name)
    token, folder = await asyncio.to_thread(prompt_files.expect, directory, found.id, name, default)
    try:
        with tempfile.NamedTemporaryFile(prefix="rpbx-upload-") as tmp:
            tmp.write(data)
            tmp.flush()
            await sounds.to_phone_wav(
                FilePath(tmp.name), fmt, folder / "before.wav", prompt_files.MAX_SECONDS,
                "prompts.too_long",
            )  # fmt: skip
        waiting = await asyncio.to_thread(prompt_files.fill_pending, directory, token)
    except BaseException:
        await asyncio.to_thread(prompt_files.remove_pending, directory, token)
        raise
    return _pending_out(waiting)


def _pending_out(waiting: prompt_files.Pending) -> PendingOut:
    return PendingOut(
        token=waiting.token,
        before=ReportOut(**vars(waiting.before)),
        after=ReportOut(**vars(waiting.after)),
    )


@router.post(
    "/files/{voice}/{no}/recording",
    status_code=status.HTTP_201_CREATED,
    summary="Record a prompt by phone (admin): the extension dials *77 within 10 minutes",
)
async def record(
    voice: VoiceId, no: Number, body: RecordIn, request: Request, db: Db, user: Admin
) -> ExpectedOut:
    directory = sounds_directory(request)
    found = prompts.find(request.app.state.settings, voice)
    name = _prompt(found, no).name
    default = _default(request, found, name)
    token, _ = await asyncio.to_thread(prompt_files.expect, directory, found.id, name, default)
    try:
        rec = await sounds.arm_recording(db, sounds.PROMPT_RECORDING_ID, body.extension, token)
        audit(db, "prompt.record_start", actor=user, target=f"prompt:{found.id}/{name}",
              ip=client_ip(request), details={"extension": body.extension})  # fmt: skip
        await db.commit()
    except BaseException:
        await asyncio.to_thread(prompt_files.remove_pending, directory, token)
        raise
    request_apply(request)
    return ExpectedOut(token=token, extension=rec.extension, until=rec.until)


@router.get(
    "/pending/{token}", summary="Has the recording by phone arrived? (admin); null = not yet"
)
async def arrived(token: Token, request: Request, db: Db, _user: Admin) -> PendingOut | None:
    rec = await sounds.current_recording(db)  # before the look at the files
    sound = await asyncio.to_thread(prompt_files.arrived, sounds_directory(request), token)
    if isinstance(sound, prompt_files.Pending):
        return _pending_out(sound)
    if sound is not None:
        raise AppError(422, sound, "The recording cannot be used")
    if rec is None or rec.pending != token:
        raise AppError(409, "prompts.recording_over", "Nothing was recorded in time")
    return None


@router.get(
    "/pending/{token}/{version}", summary="Listen to a sound that is not confirmed yet (admin)"
)
async def pending_audio(
    token: Token, version: Literal["before", "after"], request: Request, _user: Admin
) -> Response:
    folder, _ = prompt_files.pending(sounds_directory(request), token)
    return _wav(await asyncio.to_thread((folder / f"{version}.wav").read_bytes))


@router.post(
    "/pending/{token}/use",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Use this sound from the next call on (admin)",
)
async def confirm(token: Token, body: ConfirmIn, request: Request, db: Db, user: Admin) -> Response:
    await networks.lock(db)
    voice_id, name = await asyncio.to_thread(
        prompt_files.confirm, sounds_directory(request), token, body.prepared
    )
    await _changed(request, db, user, "prompt.replace", voice_id, name, prepared=body.prepared)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/pending/{token}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Do not use this sound (admin)",
)
async def cancel(token: Token, request: Request, db: Db, _user: Admin) -> Response:
    rec = await sounds.current_recording(db)
    if rec is not None and rec.pending == token and await sounds.disarm_recording(db):
        await db.commit()
        request_apply(request)
    await asyncio.to_thread(prompt_files.cancel, sounds_directory(request), token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/files/{voice}/{no}/previous",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Back to the previous version (admin); a second time swaps them again",
)
async def go_back(voice: VoiceId, no: Number, request: Request, db: Db, user: Admin) -> Response:
    found = prompts.find(request.app.state.settings, voice)
    name = _prompt(found, no).name
    await networks.lock(db)
    await asyncio.to_thread(prompt_files.swap, sounds_directory(request), found.id, name)
    await _changed(request, db, user, "prompt.previous", found.id, name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/files/{voice}/{no}/default",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Back to the default (admin); the own sound is kept as the previous version",
)
async def to_default(voice: VoiceId, no: Number, request: Request, db: Db, user: Admin) -> Response:
    found = prompts.find(request.app.state.settings, voice)
    name = _prompt(found, no).name
    await networks.lock(db)
    if await asyncio.to_thread(prompt_files.use_default, sounds_directory(request), found.id, name):
        await _changed(request, db, user, "prompt.default", found.id, name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _changed(
    request: Request, db: AsyncSession, user: User, action: str, voice: str, name: str, **details
) -> None:
    audit(db, action, actor=user, target=f"prompt:{voice}/{name}", ip=client_ip(request),
          details=details)  # fmt: skip
    await db.commit()
    request_apply(request)

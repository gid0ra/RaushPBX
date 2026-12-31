"""Voices the admin adds, and ZIP files with their sounds (rpbx.own_voices). Admin only."""

import asyncio
import logging
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, Field, StringConstraints

from rpbx import networks, own_voices, prompt_files, prompt_zip, recordings, sounds, voices
from rpbx.api import prompts
from rpbx.api.asterisk import request_apply
from rpbx.api.prompt_files import Admin, ConfirmIn, Db, Token, VoiceId, sounds_directory
from rpbx.audit import audit
from rpbx.auth.deps import client_ip
from rpbx.errors import AppError

log = logging.getLogger(__name__)
router = APIRouter(prefix="/prompts", tags=["prompts"])

SHOWN_NAMES = 50


def _text(least: int, most: int):
    # One line, nothing invisible.
    return Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=least, max_length=most, pattern=r"^[^\x00-\x1f\x7f]*$"
        ),
    ]


class OwnVoiceIn(BaseModel):
    name: _text(1, 60)
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    gender: Literal["male", "female"] | None = None
    source: _text(0, 200) = Field("", description="Who speaks, or where it comes from")
    license: _text(0, 200) = Field("", description="The right to use the recordings")


class OwnVoiceOut(BaseModel):
    id: str


class ZipIn(BaseModel):
    token: str


class ZipPrompt(BaseModel):
    no: int = Field(description="Row of the recording sheet")
    name: str
    text: str
    replaces: bool = Field(description="The voice has a sound for it already")
    problems: list[str]
    error: str | None = Field(description="Why this file cannot be used")


class ZipOut(BaseModel):
    voice: str
    working: bool
    done: int
    total: int
    error: str | None = Field(description="Why the whole ZIP file cannot be used")
    prompts: list[ZipPrompt] = Field(description="Files that belong to a prompt")
    missing: int = Field(description="Prompts still without a sound of this voice afterwards")
    doubled: list[str] = Field(description="Prompts whose file name had two endings")
    twice: list[str] = Field(description="Prompts with two files: none is used")
    unknown: list[str] = Field(description="Audio files that belong to no prompt (the first ones)")
    unknown_count: int
    ignored: int = Field(description="Files that are not audio")


@router.post("/voices", status_code=status.HTTP_201_CREATED, summary="Add an own voice (admin)")
async def create(body: OwnVoiceIn, request: Request, db: Db, user: Admin) -> OwnVoiceOut:
    directory = sounds_directory(request)
    await networks.lock(db)
    voice_id = await asyncio.to_thread(
        own_voices.create, directory, body.language, body.gender,
        {"name": body.name, "source": body.source, "license": body.license},
    )  # fmt: skip
    audit(db, "prompt.voice_add", actor=user, target=f"voice:{voice_id}", ip=client_ip(request),
          details={"name": body.name, "language": body.language})  # fmt: skip
    await db.commit()
    request_apply(request)
    return OwnVoiceOut(id=voice_id)


@router.delete(
    "/voices/{voice}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an own voice with all its sounds (admin); not while it is in use",
)
async def delete(voice: VoiceId, request: Request, db: Db, user: Admin) -> Response:
    directory = sounds_directory(request)
    settings = request.app.state.settings
    await networks.lock(db)
    found = prompts.find(settings, voice)
    if (await voices.chosen(db, prompts.installed(settings))).id == found.id:
        raise AppError(409, "prompts.voice_in_use", "Callers hear this voice: choose another first")
    await asyncio.to_thread(own_voices.delete, directory, found)
    audit(db, "prompt.voice_delete", actor=user, target=f"voice:{found.id}", ip=client_ip(request),
          details={"name": found.names["en"]})  # fmt: skip
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/voices/{voice}/zip",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a ZIP file for an own voice (admin); it is checked first and changes nothing",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload_zip(voice: VoiceId, request: Request, _user: Admin) -> ZipIn:
    # The body is the file itself and is read here: a form would be stored before anybody
    # has looked at the permission.
    directory = sounds_directory(request)
    found = prompts.find(request.app.state.settings, voice)
    if not found.own:
        raise AppError(409, "prompts.voice_not_own", "Add an own voice for a ZIP file")
    token, folder = await asyncio.to_thread(own_voices.new_zip, directory, found.id)
    try:
        size = 0
        with (folder / "in.zip").open("wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > prompt_zip.MAX_ZIP_BYTES:
                    raise AppError(413, "prompts.zip_too_large", "The ZIP file is over 100 MB")
                await asyncio.to_thread(out.write, chunk)
        archive = await asyncio.to_thread(prompt_zip.open_zip, folder / "in.zip")
    except BaseException:
        await asyncio.to_thread(prompt_files.remove_pending, directory, token)
        raise
    jobs = request.app.state.zip_jobs
    jobs[token] = asyncio.create_task(_check(archive, folder, found), name="prompt-zip")
    jobs[token].add_done_callback(lambda _: jobs.pop(token, None))
    return ZipIn(token=token)


async def _check(archive, folder: FilePath, voice: voices.Voice) -> None:
    """Convert and examine every file that belongs to a prompt."""
    state = own_voices.ZipState(voice.id)
    try:
        with archive:
            contents = await asyncio.to_thread(
                prompt_zip.match, archive, voice.language, prompt_files.listed(voice.language)
            )
            state.total = len(contents.known)
            state.twice, state.ignored = sorted(contents.twice), contents.ignored
            state.unknown = [name[:200] for name in contents.unknown[:SHOWN_NAMES]]
            state.unknown_count = len(contents.unknown)
            state.doubled = sorted(n for n, f in contents.known.items() if f.doubled)
            unpacker = prompt_zip.Unpacker(archive)
            for name, file in contents.known.items():
                await asyncio.to_thread(own_voices.save, folder, state)
                try:
                    state.problems[name] = await _one(unpacker, file, folder, name)
                except AppError as exc:
                    if exc.code == "prompts.zip_refused":
                        raise
                    state.unusable[name] = exc.code
                state.done += 1
    except AppError as exc:
        state.error = exc.code
    except Exception:
        log.exception("checking a ZIP file with prompts failed")
        state.error = "prompts.zip_failed"
    state.working = False
    await asyncio.to_thread(own_voices.save, folder, state)
    (folder / "in.zip").unlink(missing_ok=True)


async def _one(unpacker, file: prompt_zip.Found, folder: FilePath, name: str) -> list[str]:
    data = await asyncio.to_thread(unpacker.read, file.info)
    if data is None:
        raise AppError(422, "sound.invalid_file", "This file is damaged or too large")
    fmt = sounds.detect_named(data[:16], f"x.{file.ending}")
    source, before, after = folder / "one", folder / "before", folder / "after"
    await asyncio.to_thread(source.write_bytes, data)
    # ``name`` is a name of our list, never one of the ZIP file.
    prompt_files.make_folders(folder, before / f"{name}.wav", after / f"{name}.wav")
    await sounds.to_phone_wav(
        source, fmt, before / f"{name}.wav", prompt_files.MAX_SECONDS, "prompts.too_long"
    )
    return await asyncio.to_thread(_examine, before / f"{name}.wav", after / f"{name}.wav")


def _examine(before: FilePath, after: FilePath) -> list[str]:
    audio = recordings.samples(prompt_files.read_wav(before))
    prompt_files.write_wav(after, recordings.to_pcm(recordings.prepare(audio)))
    return list(recordings.examine(audio).problems)


def _waiting(request: Request, token: str) -> tuple[FilePath, own_voices.ZipState]:
    folder, state = own_voices.load(sounds_directory(request), token)
    if state.working and token not in request.app.state.zip_jobs:  # the server was restarted
        raise AppError(404, "prompts.pending_gone", "The check was stopped: upload the file again")
    return folder, state


@router.get("/zips/{token}", summary="What is in a ZIP file, and how far the check is (admin)")
async def zip_report(token: Token, request: Request, _user: Admin) -> ZipOut:
    _, state = _waiting(request, token)
    voice = prompts.find(request.app.state.settings, state.voice)
    own = prompt_files.own_files(sounds_directory(request), voice.id)
    listed = prompt_files.listed(voice.language)
    return ZipOut(
        voice=voice.id, working=state.working, done=state.done, total=state.total,
        error=state.error, doubled=state.doubled, twice=state.twice, unknown=state.unknown,
        unknown_count=state.unknown_count, ignored=state.ignored,
        missing=sum(p.name not in own and p.name not in state.problems for p in listed),
        prompts=[
            ZipPrompt(
                no=p.no, name=p.name, text=p.texts[voice.language], replaces=p.name in own,
                problems=state.problems.get(p.name, []), error=state.unusable.get(p.name),
            )
            for p in listed
            if p.name in state.problems or p.name in state.unusable
        ],
    )  # fmt: skip


@router.get(
    "/zips/{token}/{no}/{version}", summary="Listen to a sound of a ZIP file that waits (admin)"
)
async def zip_audio(
    token: Token, no: int, version: Literal["before", "after"], request: Request, _user: Admin
) -> Response:
    folder, state = _waiting(request, token)
    name = next((p.name for p in prompt_files.table() if p.no == no), None)
    if name not in state.problems:
        raise AppError(404, "prompts.no_audio", "There is no sound for this prompt")
    data = await asyncio.to_thread((folder / version / f"{name}.wav").read_bytes)
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post(
    "/zips/{token}/use",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Use all sounds of a ZIP file (admin): all in one step",
)
async def use_zip(token: Token, body: ConfirmIn, request: Request, db: Db, user: Admin) -> Response:
    _waiting(request, token)
    await networks.lock(db)
    voice_id, count = await asyncio.to_thread(
        own_voices.apply_zip, sounds_directory(request), token, body.prepared
    )
    audit(db, "prompt.zip", actor=user, target=f"voice:{voice_id}", ip=client_ip(request),
          details={"prompts": count, "prepared": body.prepared})  # fmt: skip
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/zips/{token}", status_code=status.HTTP_204_NO_CONTENT, summary="Do not use a ZIP file (admin)"
)
async def cancel_zip(token: Token, request: Request, db: Db, _user: Admin) -> Response:
    directory = sounds_directory(request)
    await networks.lock(db)  # not while the same file is taken over
    own_voices.load(directory, token)
    if job := request.app.state.zip_jobs.get(token):
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
    await asyncio.to_thread(prompt_files.remove_pending, directory, token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

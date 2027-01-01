"""Language and voice of the system prompts (rpbx.voices): what callers hear from the PBX."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import networks, own_voices, voices
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.config import Settings
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import AppSetting, User

router = APIRouter(prefix="/prompts", tags=["prompts"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("settings.view", "sounds.manage"))]
Admin = Annotated[User, Depends(require("system.settings"))]
VoiceId = Annotated[str, Path(max_length=64)]


class VoiceOut(BaseModel):
    id: str
    language: str = Field(description="Language code, such as fa", examples=["fa"])
    names: dict[str, str] = Field(description="Name in each panel language; en is always there")
    gender: str | None
    preselected: bool = Field(description="Offered first for its language")
    computer: bool = Field(description="Made by a computer")
    own: bool = Field(description="Added by an admin; the others are part of RaushPBX")
    source: str = Field(description="Of an own voice: who speaks, or where it comes from")
    license: str = Field(description="Of an own voice: the right to use it")


class PromptsOut(BaseModel):
    voice: str = Field(description="Id of the voice in use")
    voices: list[VoiceOut] = Field(description="Installed voices")
    suggest: bool = Field(description="Tell an admin once that there are other voices")


class PromptsIn(BaseModel):
    voice: str = Field(max_length=64)


def installed(settings: Settings) -> tuple[voices.Voice, ...]:
    return own_voices.installed(settings)


def voices_out(settings: Settings) -> list[VoiceOut]:
    return [
        VoiceOut(
            id=v.id,
            language=v.language,
            names=v.names,
            gender=v.gender,
            preselected=v.preselected,
            own=v.own,
            computer=v.computer,
            source=v.source,
            license=v.license,
        )
        for v in installed(settings)
    ]


def find(settings: Settings, voice_id: str) -> voices.Voice:
    voice = voices.find(installed(settings), voice_id)
    if voice is None:
        raise AppError(404, "prompts.voice_not_installed", "This voice is not installed")
    return voice


async def sample_response(settings: Settings, voice_id: str) -> Response:
    voice = find(settings, voice_id)
    if voice.own:
        data = await asyncio.to_thread(own_voices.sample, settings, voice)
    else:
        data = await asyncio.to_thread(voices.sample, voice, settings.recordings_dir)
    if data is None:
        raise AppError(404, "prompts.no_sample", "There is no sample of this voice yet")
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-cache"})


async def _current(db: AsyncSession, settings: Settings) -> PromptsOut:
    packages = installed(settings)
    known = set(
        await db.scalars(
            select(AppSetting.key).where(AppSetting.key.in_([voices.VOICE_KEY, voices.HINT_KEY]))
        )
    )
    return PromptsOut(
        voice=(await voices.chosen(db, packages)).id,
        voices=voices_out(settings),
        suggest=len(packages) > 1 and not known,
    )


@router.get("", summary="Voice of the system prompts, and the installed ones")
async def read(request: Request, db: Db, _user: Viewer) -> PromptsOut:
    return await _current(db, request.app.state.settings)


@router.put("", summary="Choose the voice (admin); calls in progress keep theirs")
async def change(body: PromptsIn, request: Request, db: Db, user: Admin) -> PromptsOut:
    settings = request.app.state.settings
    voice = find(settings, body.voice)
    await networks.lock(db)
    before = await voices.chosen(db, installed(settings))
    await networks.store(db, voices.VOICE_KEY, voice.id)
    if voice.id != before.id:
        audit(
            db,
            "settings.update",
            actor=user,
            target="prompts",
            ip=client_ip(request),
            details={"voice": {"from": before.id, "to": voice.id}},
        )
    await db.commit()
    request_apply(request)
    return await _current(db, settings)


@router.post("/hint", status_code=204, summary="No, thanks: do not suggest a voice again (admin)")
async def answer_hint(db: Db, _user: Admin) -> None:
    await networks.lock(db)
    await networks.store(db, voices.HINT_KEY, True)
    await db.commit()


@router.get("/samples/{voice}", summary="A sentence in this voice, as a caller hears it (WAV)")
async def sample(voice: VoiceId, request: Request, _user: Viewer) -> Response:
    return await sample_response(request.app.state.settings, voice)

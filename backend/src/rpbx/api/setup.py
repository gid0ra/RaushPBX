"""The setup wizard of a new device. No login: the one-time code takes its place (rpbx.setup)."""

import asyncio
import logging
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import backup, backup_jobs, hostd, music, networks, ready_music, setup, tls, voices
from rpbx.api import prompts
from rpbx.api.asterisk import request_apply
from rpbx.api.networks import Subnets
from rpbx.audit import audit
from rpbx.auth import ratelimit
from rpbx.auth.deps import client_ip
from rpbx.auth.passwords import MIN_PANEL_PASSWORD_LENGTH, hash_password
from rpbx.call_settings import CALL_MESSAGES_KEY, TIMEZONE_KEY
from rpbx.config import Settings
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import AppSetting, Role, User
from rpbx.schedules import validate_timezone

log = logging.getLogger(__name__)
router = APIRouter(prefix="/setup", tags=["setup"])

Db = Annotated[AsyncSession, Depends(get_db)]
Code = Annotated[str, Field(min_length=1, max_length=32)]
_ATTEMPTS = ":setup"  # where a user name stands for logins; no user can be called this


class SetupState(BaseModel):
    needed: bool = Field(description="The device has no user yet: show the wizard")
    language: str | None = Field(description="Language chosen in the wizard, for new browsers")
    restoring: bool = Field(description="A backup is being restored")
    restore_error: str | None = Field(description="Why the last restore changed nothing")


class CodeIn(BaseModel):
    code: Code


class UploadedOut(BaseModel):
    name: str


class RestoreIn(BaseModel):
    code: Code
    name: str = Field(max_length=100, description="From the upload")
    passphrase: str = Field(min_length=1, max_length=200)


class Suggestions(BaseModel):
    phone: list[str]
    management: list[str]
    your_address: str | None = Field(description="null on the server itself or through a tunnel")
    can_check_updates: bool = Field(description="Ask whether to look for new releases every day")


class SetupIn(BaseModel):
    code: Code
    language: str = Field(pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,8})?$")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    phone: Subnets
    management: Subnets
    timezone: str = Field(max_length=64, examples=["Asia/Tehran"])
    voice: str | None = Field(
        default=None, max_length=64, description="Voice of the system prompts; null: English"
    )
    update_check: bool | None = Field(
        default=None, description="Look for new releases at GitHub every day; null: not asked"
    )


async def _check_code(request: Request, db: AsyncSession, code: str) -> None:
    if not await setup.needed(db):
        raise AppError(409, "setup.done", "This device is set up already")
    state, ip = request.app.state, client_ip(request)
    wait = await ratelimit.reserve_attempt(
        state.redis,
        _ATTEMPTS,
        ip,
        state.settings.login_max_failures,
        state.settings.login_lock_minutes * 60,
    )
    if wait:
        raise AppError(
            429,
            "auth.too_many_attempts",
            "Too many wrong codes, try again later",
            headers={"Retry-After": str(wait)},
        )
    if not await setup.code_is_right(db, state.secret_box, code):
        audit(db, "setup.wrong_code", actor="setup", ip=ip)
        await db.commit()
        raise AppError(403, "setup.wrong_code", "Wrong setup code")
    await ratelimit.reset(state.redis, _ATTEMPTS, ip)


@router.get("", response_model=SetupState, summary="Does this device still need its setup?")
async def state(request: Request, db: Db) -> SetupState:
    language = await db.scalar(select(AppSetting.value).where(AppSetting.key == setup.LANGUAGE_KEY))
    needed = await setup.needed(db)
    return SetupState(
        needed=needed,
        language=language if isinstance(language, str) else None,
        restoring=needed and request.app.state.backups.restoring,
        restore_error=(await backup_jobs.status(db)).restore_error if needed else None,
    )


async def _only_before_setup(db: AsyncSession) -> None:
    if not await setup.needed(db):
        raise AppError(409, "setup.done", "This device is set up already")


@router.get("/voices", summary="Installed voices of the system prompts, only before the setup")
async def list_voices(request: Request, db: Db) -> list[prompts.VoiceOut]:
    await _only_before_setup(db)
    return prompts.voices_out(request.app.state.settings)


@router.get("/voices/{voice}/sample", summary="A sentence in this voice, only before the setup")
async def voice_sample(voice: prompts.VoiceId, request: Request, db: Db) -> Response:
    """Nobody can log in yet. This gives out nothing but the one sentence of an installed voice."""
    await _only_before_setup(db)
    return await prompts.sample_response(request.app.state.settings, voice)


@router.post("/backup", summary="Bring in a backup file; the code is in a header")
async def upload(
    request: Request,
    db: Db,
    x_setup_code: Annotated[str, Header(min_length=1, max_length=32)],
    name: Annotated[str, Query(max_length=255)] = "",
) -> UploadedOut:
    """The body is the file itself. Nothing of it is read before the code is checked."""
    await _check_code(request, db, x_setup_code)
    path = await backup.receive(request.app.state.settings, name, request.stream())
    return UploadedOut(name=path.name)


@router.post("/restore", status_code=202, summary="Set the device up from a backup")
async def restore(body: RestoreIn, request: Request, db: Db) -> None:
    await _check_code(request, db, body.code)
    path = backup.find(request.app.state.settings, body.name)
    await request.app.state.backups.begin_restore(path, body.passphrase, "setup", new_device=True)


@router.post("/check", response_model=Suggestions, summary="Check the code, get suggestions")
async def check(body: CodeIn, request: Request, db: Db) -> Suggestions:
    await _check_code(request, db, body.code)
    settings, address = request.app.state.settings, client_ip(request)
    return Suggestions(
        phone=networks.as_strings(await networks.phone_networks(db, settings)),
        management=networks.as_strings(await networks.confirmed_management_networks(db, settings)),
        your_address=None if networks.is_local(address) else address,
        can_check_updates=await _can_check_updates(settings),
    )


async def _can_check_updates(settings: Settings) -> bool:
    """Not without the updater, and not with a host service that is too old for the question."""
    known = await hostd.commands(settings) or []
    if "update.auto" not in known:
        return False
    return (await hostd.update_status(settings)).get("unavailable") is None


@router.post("", status_code=204, summary="Finish the setup: creates the admin, closes the wizard")
async def finish(body: SetupIn, request: Request, db: Db, tasks: BackgroundTasks) -> None:
    await networks.lock(db)  # two people finishing at the same time: only one wins
    await _check_code(request, db, body.code)
    if request.app.state.backups.restoring:
        raise AppError(409, "backup.busy", "A backup is being restored")
    username = body.username.strip().lower()
    if not setup.USERNAME_RE.match(username):
        raise AppError(422, "setup.invalid_username", "3-64 characters: a-z 0-9 . _ -")
    if len(body.password) < MIN_PANEL_PASSWORD_LENGTH:
        raise AppError(
            422, "setup.password_too_short", f"At least {MIN_PANEL_PASSWORD_LENGTH} characters"
        )
    phone = networks.parse_networks(body.phone)
    management = networks.parse_networks(body.management)
    timezone = validate_timezone(body.timezone)
    voice = prompts.find(request.app.state.settings, body.voice or voices.ENGLISH)
    address = client_ip(request)
    if not networks.is_local(address) and not networks.contains(management, address):
        raise AppError(
            409,
            "network.would_lock_out",
            f"Your own address {address} is not in the management networks",
        )
    user = User(username=username, password_hash=hash_password(body.password), role=Role.admin)
    db.add(user)
    # An update never changes what callers hear, a new installation begins with this.
    first_music = await ready_music.preselect(
        db, ready_music.installed(request.app.state.settings.music_dir)
    )
    for key, value in {
        networks.PHONE_KEY: networks.as_strings(phone),
        networks.MANAGEMENT_KEY: networks.as_strings(management),
        TIMEZONE_KEY: timezone,
        voices.VOICE_KEY: voice.id,
        CALL_MESSAGES_KEY: True,
        music.HOLD_KEY: first_music,
        ready_music.QUEUE_KEY: first_music,
        setup.LANGUAGE_KEY: body.language,
        setup.CODE_KEY: None,
    }.items():
        await networks.store(db, key, value)
    await db.flush()
    audit(
        db,
        "setup.finished",
        actor=user,
        target=username,
        ip=address,
        details={
            "phone": networks.as_strings(phone),
            "management": networks.as_strings(management),
            "timezone": timezone,
            "voice": voice.id,
        },
    )
    await db.commit()
    request_apply(request)
    settings = request.app.state.settings
    if body.update_check is not None:
        args = {"enabled": body.update_check}
        try:
            await hostd.run(db, settings, "update.auto", args, actor=user, ip=address)
        except AppError as exc:  # stays off; the panel asks again
            log.warning("daily look for a release was not set: %s", exc.message)
    if settings.panel_https and settings.tls_dir:
        tasks.add_task(_certificate, Path(settings.tls_dir), await tls.identity(db, settings))


async def _certificate(folder: Path, who: tls.Identity) -> None:
    """The new networks may give the device more addresses. Nobody trusts its CA yet, so this is
    the last moment to make one that fits without asking. After the answer, which still needs the
    old certificate."""
    try:
        await asyncio.to_thread(tls.refresh, folder, who, keep_ca=False)
    except (OSError, ValueError) as exc:
        log.error("panel certificate after the setup: %s", exc)

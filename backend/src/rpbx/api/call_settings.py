"""Call settings stored in app_settings (admin changes, operator reads)."""

import asyncio
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import menus, own_voices, prompt_files, survey, voices
from rpbx.api.asterisk import request_apply
from rpbx.api.menus import Destination
from rpbx.asterisk.render import SENTENCES
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.call_settings import (
    CALL_MESSAGES_KEY,
    CALL_WAITING_KEY,
    HANGUP,
    INBOUND_DEFAULT_KEY,
    MAX_OUTBOUND_KEY,
    SURVEY_KEY,
    TIMEZONE_KEY,
    call_messages,
    call_waiting_default,
    inbound_default,
    max_outbound_calls,
    pbx_timezone,
    survey_enabled,
)
from rpbx.config import Settings
from rpbx.deps import get_session as get_db
from rpbx.models import AppSetting, User
from rpbx.routes import validate_max_outbound
from rpbx.schedules import DEFAULT_TIMEZONE, validate_timezone

router = APIRouter(prefix="/settings", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[
    User, Depends(require("settings.view", "routes.view", "hours.view", "queues.view"))
]
Admin = Annotated[User, Depends(require("system.settings"))]


class CallSettings(BaseModel):
    max_outbound_calls: int | None = Field(
        default=None, description="Outside calls at the same time over all trunks; empty = no limit"
    )
    inbound_default: Destination = Field(
        description="Calls to numbers without an inbound route: extension, menu or hang up (refuse)"
    )
    inbound_default_extension: str | None = Field(
        default=None,
        max_length=8,
        description="Up to v0.3: the extension of inbound_default; empty when it is not one",
    )
    timezone: str = Field(
        default=DEFAULT_TIMEZONE, description="Time zone of office hours (IANA name)"
    )
    call_waiting: bool = Field(
        default=True,
        description="An extension in a call gets a second one (extensions can differ)",
    )
    call_messages: bool = Field(
        default=False,
        description="Callers hear why an extension (busy, no answer, phone off) or a full trunk"
        " could not be reached",
    )
    call_messages_missing: list[str] = Field(
        default=[],
        description="Prompts of these messages that the chosen voice does not have: callers hear"
        " only a tone there",
    )
    survey: bool = Field(
        default=False,
        description="Main switch of the survey after queue calls; each queue has its own switch",
    )
    survey_missing: list[str] = Field(
        default=[],
        description="Prompts of the survey that the chosen voice does not have: then it does not"
        " play and cannot be switched on",
    )


class CallSettingsUpdate(BaseModel):
    """Only the fields sent are changed."""

    max_outbound_calls: int | None = None
    inbound_default: Destination | None = None
    inbound_default_extension: str | None = Field(
        default=None, max_length=8, description="Up to v0.3; empty = refuse"
    )
    timezone: str | None = Field(default=None, max_length=64, examples=["Asia/Tehran"])
    call_waiting: bool | None = None
    call_messages: bool | None = None
    survey: bool | None = None


async def _missing(db: AsyncSession, settings: Settings) -> list[str]:
    packages = await asyncio.to_thread(own_voices.installed, settings)
    voice = await voices.chosen(db, packages)
    own: dict[str, Path] = {}
    if settings.sounds_dir:
        own = prompt_files.own_files(Path(settings.sounds_dir), voice.id)
    return voices.silent(voice, packages, own, (*SENTENCES, "all-circuits-busy-now"))


async def _current(db: AsyncSession, settings: Settings) -> CallSettings:
    dest = await inbound_default(db)
    return CallSettings(
        max_outbound_calls=await max_outbound_calls(db),
        inbound_default=Destination(**dest),
        inbound_default_extension=dest["target"] if dest["type"] == "extension" else None,
        timezone=await pbx_timezone(db),
        call_waiting=await call_waiting_default(db),
        call_messages=await call_messages(db),
        call_messages_missing=await _missing(db, settings),
        survey=await survey_enabled(db),
        survey_missing=await survey.missing(db, settings),
    )


async def _store(db: AsyncSession, key: str, value: Any, delete_when_none: bool) -> None:
    row = await db.get(AppSetting, key)
    if value is None and delete_when_none:
        if row is not None:
            await db.delete(row)
    elif row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


@router.get("/calls", response_model=CallSettings, summary="Call settings")
async def get_call_settings(request: Request, db: Db, _user: Viewer) -> CallSettings:
    return await _current(db, request.app.state.settings)


@router.put("/calls", response_model=CallSettings, summary="Change call settings (admin)")
async def put_call_settings(
    body: CallSettingsUpdate, request: Request, db: Db, user: Admin
) -> CallSettings:
    old = await _current(db, request.app.state.settings)
    sent = body.model_fields_set
    changes: dict[str, dict[str, Any]] = {}
    if "max_outbound_calls" in sent:
        value = validate_max_outbound(body.max_outbound_calls)
        if value != old.max_outbound_calls:
            await _store(db, MAX_OUTBOUND_KEY, value, delete_when_none=True)
            changes["max_outbound_calls"] = {"from": old.max_outbound_calls, "to": value}
    new: Any = None
    if "inbound_default" in sent:
        new = body.inbound_default.model_dump() if body.inbound_default else dict(HANGUP)
    elif "inbound_default_extension" in sent:
        number = (body.inbound_default_extension or "").strip()
        new = {"type": "extension", "target": number} if number else dict(HANGUP)
    if new is not None:
        dest = menus.clean_destination(new, allow_repeat=False)
        await menus.check_destination(db, dest)
        before = old.inbound_default.model_dump(exclude_none=True)
        if dest != before:
            # Stored even for hang up: no row means the built-in default (extension 1001).
            await _store(db, INBOUND_DEFAULT_KEY, dest, delete_when_none=False)
            changes["inbound_default"] = {"from": before, "to": dest}
    if "timezone" in sent and body.timezone is not None:
        tz = validate_timezone(body.timezone)
        if tz != old.timezone:
            await _store(db, TIMEZONE_KEY, tz, delete_when_none=False)
            changes["timezone"] = {"from": old.timezone, "to": tz}
    if body.call_waiting is not None and body.call_waiting != old.call_waiting:
        await _store(db, CALL_WAITING_KEY, body.call_waiting, delete_when_none=False)
        changes["call_waiting"] = {"from": old.call_waiting, "to": body.call_waiting}
    if body.call_messages is not None and body.call_messages != old.call_messages:
        await _store(db, CALL_MESSAGES_KEY, body.call_messages, delete_when_none=False)
        changes["call_messages"] = {"from": old.call_messages, "to": body.call_messages}
    if body.survey is not None and body.survey != old.survey:
        if body.survey:
            await survey.check_voice(db, request.app.state.settings)
        await _store(db, SURVEY_KEY, body.survey, delete_when_none=False)
        changes["survey"] = {"from": old.survey, "to": body.survey}
    if changes:
        audit(
            db,
            "settings.update",
            actor=user,
            target="calls",
            ip=client_ip(request),
            details=changes,
        )
        await db.commit()
        request_apply(request)
    return await _current(db, request.app.state.settings)

"""Call settings stored in app_settings (admin changes, operator reads)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import menus
from rpbx.api.asterisk import request_apply
from rpbx.api.menus import Destination
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.call_settings import (
    HANGUP,
    INBOUND_DEFAULT_KEY,
    MAX_OUTBOUND_KEY,
    inbound_default,
    max_outbound_calls,
)
from rpbx.deps import get_session as get_db
from rpbx.models import AppSetting, User
from rpbx.routes import validate_max_outbound

router = APIRouter(prefix="/settings", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]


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


class CallSettingsUpdate(BaseModel):
    """Only the fields sent are changed."""

    max_outbound_calls: int | None = None
    inbound_default: Destination | None = None
    inbound_default_extension: str | None = Field(
        default=None, max_length=8, description="Up to v0.3; empty = refuse"
    )


async def _current(db: AsyncSession) -> CallSettings:
    dest = await inbound_default(db)
    return CallSettings(
        max_outbound_calls=await max_outbound_calls(db),
        inbound_default=Destination(**dest),
        inbound_default_extension=dest["target"] if dest["type"] == "extension" else None,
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
async def get_call_settings(db: Db, _user: Viewer) -> CallSettings:
    return await _current(db)


@router.put("/calls", response_model=CallSettings, summary="Change call settings (admin)")
async def put_call_settings(
    body: CallSettingsUpdate, request: Request, db: Db, user: Admin
) -> CallSettings:
    old = await _current(db)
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
    return await _current(db)

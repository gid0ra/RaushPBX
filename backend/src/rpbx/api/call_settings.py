"""Call settings stored in app_settings (admin changes, operator reads)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.call_settings import MAX_OUTBOUND_KEY, max_outbound_calls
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


@router.get("/calls", response_model=CallSettings, summary="Call settings")
async def get_call_settings(db: Db, _user: Viewer) -> CallSettings:
    return CallSettings(max_outbound_calls=await max_outbound_calls(db))


@router.put("/calls", response_model=CallSettings, summary="Change call settings (admin)")
async def put_call_settings(
    body: CallSettings, request: Request, db: Db, user: Admin
) -> CallSettings:
    value = validate_max_outbound(body.max_outbound_calls)
    old = await max_outbound_calls(db)
    if value != old:
        row = await db.get(AppSetting, MAX_OUTBOUND_KEY)
        if value is None:
            if row is not None:
                await db.delete(row)
        elif row is None:
            db.add(AppSetting(key=MAX_OUTBOUND_KEY, value=value))
        else:
            row.value = value
        audit(
            db,
            "settings.update",
            actor=user,
            target="calls",
            ip=client_ip(request),
            details={"max_outbound_calls": {"from": old, "to": value}},
        )
        await db.commit()
        request_apply(request)
    return CallSettings(max_outbound_calls=value)

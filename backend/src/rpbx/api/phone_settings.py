"""Settings for all desk phones: the optional default password of their web pages (admin)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import web_password
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User

router = APIRouter(prefix="/settings/phones", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require("system.settings"))]
Generator = Annotated[User, Depends(require("system.settings", "phones.manage"))]
Secrets = Annotated[User, Depends(require("phones.secrets"))]


class DefaultWebPassword(BaseModel):
    enabled: bool
    set_at: datetime | None = Field(description="Last change of the default password")


class DefaultWebPasswordIn(BaseModel):
    password: str | None = Field(
        description="Must fit every brand: 8 to 25 characters; null = off", repr=False
    )


class WebPasswordOut(BaseModel):
    username: str = web_password.USER_NAME
    password: str
    source: str = Field(description="phone or default")


async def _state(db: AsyncSession) -> DefaultWebPassword:
    now = await web_password.default(db)
    return DefaultWebPassword(enabled=now is not None, set_at=now.set_at if now else None)


@router.get(
    "", response_model=DefaultWebPassword, summary="Default web password of phones: on or off"
)
async def get_default(db: Db, _user: Admin) -> DefaultWebPassword:
    return await _state(db)


@router.put(
    "", response_model=DefaultWebPassword, summary="Set or turn off the default web password"
)
async def put_default(
    body: DefaultWebPasswordIn, request: Request, db: Db, user: Admin
) -> DefaultWebPassword:
    if body.password is not None:
        need(user, "phones.secrets")  # whoever sets it can open the web pages of the phones
        web_password.validate(body.password, web_password.RULES)
    if await web_password.store_default(db, request.app.state.secret_box, body.password):
        audit(
            db,
            "settings.phone_web_password",
            actor=user,
            target="phones",
            ip=client_ip(request),
            details={"change": "off" if body.password is None else "set"},
        )
        await db.commit()
    return await _state(db)


@router.get(
    "/web-password",
    response_model=WebPasswordOut,
    summary="Reveal the default web password (admin, audited)",
)
async def reveal_default(request: Request, db: Db, user: Secrets) -> WebPasswordOut:
    now = await web_password.default(db)
    if now is None:
        raise AppError(404, "phone.web_password_not_set", "No default web password is set")
    audit(
        db,
        "settings.reveal_phone_web_password",
        actor=user,
        target="phones",
        ip=client_ip(request),
    )
    await db.commit()
    password = request.app.state.secret_box.decrypt(now.password_enc)
    return WebPasswordOut(password=password, source=now.source)


@router.post(
    "/web-password/generate",
    response_model=WebPasswordOut,
    summary="A random password that fits every brand; it is not saved (admin)",
)
async def generate(_user: Generator) -> WebPasswordOut:
    return WebPasswordOut(password=web_password.generate(), source="generated")

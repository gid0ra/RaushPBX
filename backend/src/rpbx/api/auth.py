from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.audit import audit
from rpbx.auth import ratelimit
from rpbx.auth.deps import client_ip, current_session, current_user, over_https
from rpbx.auth.passwords import DUMMY_HASH, hash_password, needs_rehash, verify_password
from rpbx.auth.sessions import COOKIE_NAME, Session, create_session, delete_session
from rpbx.call_settings import pbx_timezone
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User
from rpbx.permissions import ROLES

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: int
    username: str
    role: str = Field(description="admin, operator or the key of an own role")
    role_name: str | None = Field(description="Name of an own role; the panel names the others")
    permissions: list[str] = Field(description="What the user may do; the panel shows only that")
    last_login_at: datetime | None
    timezone: str = Field(description="Time zone of the PBX: the panel shows every time in it")


async def _user_out(db: AsyncSession, user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        role=user.role,
        role_name=None if user.role in ROLES else user.role_row.name,
        permissions=user.permissions,
        last_login_at=user.last_login_at,
        timezone=await pbx_timezone(db),
    )


Db = Annotated[AsyncSession, Depends(get_db)]


@router.post(
    "/login",
    response_model=UserOut,
    responses={
        401: {"description": "auth.invalid_credentials"},
        429: {"description": "auth.too_many_attempts"},
    },
)
async def login(body: LoginRequest, request: Request, response: Response, db: Db) -> UserOut:
    settings = request.app.state.settings
    redis = request.app.state.redis
    ip = client_ip(request)
    username = body.username.strip().lower()

    wait = await ratelimit.reserve_attempt(
        redis, username, ip, settings.login_max_failures, settings.login_lock_minutes * 60
    )
    if wait:
        raise AppError(
            429,
            "auth.too_many_attempts",
            "Too many failed logins, try again later",
            headers={"Retry-After": str(wait)},
        )

    user = await db.scalar(select(User).where(User.username == username))
    valid = verify_password(user.password_hash if user else DUMMY_HASH, body.password)
    if not (user and valid and user.is_active):
        audit(db, "auth.login_failed", actor=username, ip=ip)
        await db.commit()
        raise AppError(401, "auth.invalid_credentials", "Wrong username or password")

    await ratelimit.reset(redis, username, ip)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.last_login_at = datetime.now(UTC)
    audit(db, "auth.login", actor=user, ip=ip)
    await db.commit()

    token = await create_session(redis, user.id, settings.session_idle_minutes * 60)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_absolute_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure or over_https(request),
        samesite="strict",
        path="/",
    )
    return await _user_out(db, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    db: Db,
    session: Annotated[Session, Depends(current_session)],
) -> None:
    await delete_session(request.app.state.redis, session)
    user = await db.get(User, session.user_id)
    audit(db, "auth.logout", actor=user or f"user:{session.user_id}", ip=client_ip(request))
    await db.commit()
    response.delete_cookie(COOKIE_NAME, path="/")


@router.get("/me", response_model=UserOut)
async def me(user: Annotated[User, Depends(current_user)], db: Db) -> UserOut:
    return await _user_out(db, user)

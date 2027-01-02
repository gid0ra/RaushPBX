from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.audit import audit
from rpbx.auth import ratelimit
from rpbx.auth.deps import (
    NOT_AUTHENTICATED,
    client_ip,
    current_session,
    current_user,
    over_https,
    signed_in_user,
)
from rpbx.auth.passwords import (
    DUMMY_HASH,
    MAX_PANEL_PASSWORD_LENGTH,
    check_new_password,
    hash_password,
    needs_rehash,
    verify_password,
)
from rpbx.auth.sessions import (
    COOKIE_NAME,
    Session,
    confirm_session,
    create_session,
    delete_session,
    delete_token,
    delete_user_sessions,
)
from rpbx.call_settings import pbx_timezone
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User
from rpbx.permissions import ROLES

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class PasswordChange(BaseModel):
    # No limits here: the error of a limit would repeat what was sent.
    current: str
    new: str


class PasswordAgain(BaseModel):
    password: str  # no limits, as above


class UserOut(BaseModel):
    id: int
    username: str
    role: str = Field(description="admin, operator or the key of an own role")
    role_name: str | None = Field(description="Name of an own role; the panel names the others")
    permissions: list[str] = Field(description="What the user may do; the panel shows only that")
    must_change_password: bool = Field(description="Only PUT /auth/password is open until then")
    last_login_at: datetime | None
    timezone: str = Field(description="Time zone of the PBX: the panel shows every time in it")


async def _user_out(db: AsyncSession, user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        role=user.role,
        role_name=None if user.role in ROLES else user.role_row.name,
        permissions=[] if user.must_change_password else user.permissions,
        must_change_password=user.must_change_password,
        last_login_at=user.last_login_at,
        timezone=await pbx_timezone(db),
    )


Db = Annotated[AsyncSession, Depends(get_db)]


async def _count_attempt(request: Request, username: str) -> None:
    settings = request.app.state.settings
    wait = await ratelimit.reserve_attempt(
        request.app.state.redis,
        username,
        client_ip(request),
        settings.login_max_failures,
        settings.login_lock_minutes * 60,
    )
    if wait:
        raise AppError(
            429,
            "auth.too_many_attempts",
            "Too many failed attempts, try again later",
            headers={"Retry-After": str(wait)},
        )


def _check_own(user: User, password: str) -> None:
    if len(password) > MAX_PANEL_PASSWORD_LENGTH or not verify_password(
        user.password_hash, password
    ):
        raise AppError(422, "auth.wrong_password", "The present password is wrong")


async def _start_session(request: Request, response: Response, user_id: int) -> str:
    settings = request.app.state.settings
    token = await create_session(
        request.app.state.redis, user_id, settings.session_idle_minutes * 60
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_absolute_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure or over_https(request),
        samesite="strict",
        path="/",
    )
    return token


@router.post(
    "/login",
    response_model=UserOut,
    responses={
        401: {"description": "auth.invalid_credentials"},
        429: {"description": "auth.too_many_attempts"},
    },
)
async def login(body: LoginRequest, request: Request, response: Response, db: Db) -> UserOut:
    redis = request.app.state.redis
    ip = client_ip(request)
    username = body.username.strip().lower()
    await _count_attempt(request, username)

    user = await db.scalar(select(User).where(User.username == username))
    valid = verify_password(user.password_hash if user else DUMMY_HASH, body.password)
    if not (user and valid and user.is_active):
        audit(db, "auth.login_failed", actor=username, ip=ip)
        await db.commit()
        raise AppError(401, "auth.invalid_credentials", "Wrong username or password")

    await ratelimit.reset(redis, username, ip)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    checked = user.password_hash
    user.last_login_at = datetime.now(UTC)
    audit(db, "auth.login", actor=user, ip=ip)
    await db.commit()

    user_id = user.id
    token = await _start_session(request, response, user_id)
    # A new password or a disabled user since the check above has ended all sessions, maybe before
    # this one.
    now = await db.scalar(
        select(User)
        .where(User.id == user_id, User.is_active)
        .execution_options(populate_existing=True)
    )
    if now is None or now.password_hash != checked:
        await delete_token(redis, token, user_id)
        raise AppError(401, "auth.invalid_credentials", "Wrong username or password")
    return await _user_out(db, now)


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
async def me(user: Annotated[User, Depends(signed_in_user)], db: Db) -> UserOut:
    return await _user_out(db, user)


@router.put(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change your own password; your other sessions end",
    responses={
        422: {"description": "auth.wrong_password, or password.* when the new one is refused"},
        429: {"description": "auth.too_many_attempts"},
    },
)
async def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    db: Db,
    me: Annotated[User, Depends(signed_in_user)],
) -> None:
    redis, ip = request.app.state.redis, client_ip(request)
    # Counted together with wrong logins: an open browser is no way to guess the password.
    await _count_attempt(request, me.username)
    user = await db.scalar(
        select(User)
        .where(User.id == me.id)
        .with_for_update(of=User)
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active:
        raise NOT_AUTHENTICATED
    try:
        _check_own(user, body.current)
        await ratelimit.reset(redis, user.username, ip)
        check_new_password(body.new, user.username, user.password_hash)
    except AppError as exc:
        audit(db, "auth.password_change_refused", actor=user, ip=ip, details={"reason": exc.code})
        await db.commit()
        raise
    user.password_hash = hash_password(body.new)
    user.must_change_password = False
    audit(db, "auth.password_changed", actor=user, ip=ip)
    await db.commit()
    await delete_user_sessions(redis, user.id)
    await _start_session(request, response, user.id)


@router.post(
    "/confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Give your password again before a dangerous change; it counts for 10 minutes",
    responses={
        422: {"description": "auth.wrong_password"},
        429: {"description": "auth.too_many_attempts"},
    },
)
async def confirm(
    body: PasswordAgain,
    request: Request,
    db: Db,
    session: Annotated[Session, Depends(current_session)],
    user: Annotated[User, Depends(current_user)],
) -> None:
    redis, ip = request.app.state.redis, client_ip(request)
    await _count_attempt(request, user.username)
    try:
        _check_own(user, body.password)
    except AppError:
        audit(db, "auth.confirm_failed", actor=user, ip=ip)
        await db.commit()
        raise
    await ratelimit.reset(redis, user.username, ip)
    await confirm_session(redis, session)

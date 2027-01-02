"""Authentication and permission dependencies for routes."""

import ipaddress
import time
from collections.abc import Awaitable, Callable

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.auth.sessions import COOKIE_NAME, Session, load_session
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User
from rpbx.permissions import ALL

NOT_AUTHENTICATED = AppError(401, "auth.not_authenticated", "Login required")
CHANGE_PASSWORD = AppError(403, "auth.password_change_needed", "Choose your own password first")
CONFIRM_PASSWORD = AppError(403, "auth.confirm_password", "Give your password again")
CONFIRMED_SECONDS = 10 * 60
FORBIDDEN = AppError(403, "auth.forbidden", "Not allowed for your role")


def client_ip(request: Request) -> str:
    """The address the request comes from. The panel's web server (nginx) is on the same host
    and names the real client in X-Real-IP; the header counts only from there."""
    peer = request.client.host if request.client else "unknown"
    try:
        if ipaddress.ip_address(peer).is_loopback:
            named = ipaddress.ip_address(request.headers.get("x-real-ip", peer))
            return str(getattr(named, "ipv4_mapped", None) or named)
    except ValueError:
        pass
    return peer


def over_https(request: Request) -> bool:
    """Whether the browser came over HTTPS. As above, only nginx on this host is believed."""
    peer = request.client.host if request.client else "unknown"
    try:
        local = ipaddress.ip_address(peer).is_loopback
    except ValueError:
        local = False
    return local and request.headers.get("x-forwarded-proto") == "https"


async def current_session(request: Request) -> Session:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise NOT_AUTHENTICATED
    s = request.app.state.settings
    session = await load_session(
        request.app.state.redis,
        token,
        s.session_idle_minutes * 60,
        s.session_absolute_hours * 3600,
    )
    if session is None:
        raise NOT_AUTHENTICATED
    return session


async def signed_in_user(
    session: Session = Depends(current_session),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> User:
    user = await db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise NOT_AUTHENTICATED
    return user


async def current_user(user: User = Depends(signed_in_user)) -> User:  # noqa: B008
    """Until the user has chosen a password of their own, nothing but that is open."""
    if user.must_change_password:
        raise CHANGE_PASSWORD
    return user


def require(*permissions: str) -> Callable[..., Awaitable[User]]:
    """The route is only for users with (one of) these permissions (see ``rpbx.permissions``)."""
    if not permissions or not ALL.issuperset(permissions):
        raise ValueError(f"unknown permission in {permissions}")

    async def dependency(user: User = Depends(current_user)) -> User:  # noqa: B008
        if not set(permissions).intersection(user.permissions):
            raise FORBIDDEN
        return user

    dependency.permissions = permissions
    return dependency


def check_sure(session: Session) -> None:
    """The user gave their own password a short time ago, at the sign-in or with
    POST /api/auth/confirm. For dangerous changes an open browser alone is not enough."""
    if time.time() - session.confirmed_at > CONFIRMED_SECONDS:
        raise CONFIRM_PASSWORD


def require_sure(permission: str) -> Callable[..., Awaitable[User]]:
    """As ``require``, for dangerous changes (see ``check_sure``)."""

    async def dependency(
        user: User = Depends(require(permission)),  # noqa: B008
        session: Session = Depends(current_session),  # noqa: B008
    ) -> User:
        check_sure(session)
        return user

    return dependency


def need(user: User, permission: str) -> None:
    """For a part of a route that needs more than the route itself."""
    if permission not in user.permissions:
        raise FORBIDDEN

"""Users of the panel (see rpbx.roles for who may do what to whom)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import roles
from rpbx.audit import audit
from rpbx.auth.deps import check_sure, client_ip, current_session, require, require_sure
from rpbx.auth.passwords import generate_password, hash_password
from rpbx.auth.sessions import Session, delete_user_sessions
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import PanelRole, User
from rpbx.permissions import ROLES
from rpbx.setup import USERNAME_RE

router = APIRouter(prefix="/users", tags=["users"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require("users.manage"))]
SureAdmin = Annotated[User, Depends(require_sure("users.manage"))]
UserId = Annotated[int, Path(ge=1, le=2**31 - 1)]
CONFIRM = {403: {"description": "auth.confirm_password: POST /api/auth/confirm first"}}


class UserIn(BaseModel):
    username: str = Field(max_length=200, examples=["reception"])
    role: str = Field(max_length=16, description="Key of the role")


class RoleChoice(BaseModel):
    role: str = Field(max_length=16, description="Key of the role")


class ActiveIn(BaseModel):
    active: bool


class PanelUserOut(BaseModel):
    id: int
    username: str
    role: str
    role_name: str | None = Field(description="Name of an own role; the panel names the others")
    is_active: bool
    must_change_password: bool = Field(description="At the next sign-in")
    created_at: datetime
    last_login_at: datetime | None
    own: bool = Field(description="You yourself")
    may_change: bool = Field(description="Not you, and nobody who may do more than you")


class RoleName(BaseModel):
    key: str
    name: str | None


class UsersOut(BaseModel):
    users: list[PanelUserOut]
    roles: list[RoleName] = Field(description="Roles that you can give")


class NewPassword(BaseModel):
    user: PanelUserOut
    password: str = Field(description="Shown only now; it is changed at the first sign-in")


def _role_name(role: PanelRole) -> str | None:
    return None if role.key in ROLES else role.name


def _out(user: User, role: PanelRole, actor: User) -> PanelUserOut:
    own = user.id == actor.id
    return PanelUserOut(
        id=user.id,
        username=user.username,
        role=role.key,
        role_name=_role_name(role),
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        own=own,
        may_change=not own and roles.may_do(role) <= set(actor.permissions),
    )


async def _target(db: AsyncSession, user_id: int, actor: User) -> User:
    """The user to change, locked until the end of the transaction."""
    await roles.one_at_a_time(db, actor)
    user = await db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update(of=User)
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise AppError(404, "user.not_found", "This user does not exist")
    if user.id == actor.id:
        raise AppError(409, "user.own", "You cannot do this to yourself")
    roles.check_within(actor, user.permissions)
    return user


async def _role(db: AsyncSession, key: str, actor: User) -> PanelRole:
    """A role to give. Locked: it is not deleted or given more rights meanwhile."""
    role = await roles.get(db, key, lock=True)
    roles.check_within(actor, roles.may_do(role))
    return role


@router.get("", response_model=UsersOut, summary="Users, and the roles you can give")
async def list_users(db: Db, actor: Admin) -> UsersOut:
    users = await db.scalars(select(User).order_by(User.username))
    rows = await db.scalars(select(PanelRole).order_by(func.lower(PanelRole.name)))
    mine = set(actor.permissions)
    return UsersOut(
        users=[_out(u, u.role_row, actor) for u in users],
        roles=[
            RoleName(key=r.key, name=_role_name(r))
            for r in sorted(rows, key=lambda r: r.key not in ROLES)
            if roles.may_do(r) <= mine
        ],
    )


async def add_user(
    db: AsyncSession, request: Request, actor: User, body: UserIn
) -> tuple[User, str]:
    """The new user and the password, in the current transaction; the caller has checked that the
    actor is sure (``check_sure``), and commits. A name in use fails then."""
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise AppError(422, "user.invalid_username", "3-64 characters: a-z 0-9 . _ -")
    await roles.one_at_a_time(db, actor)
    role = await _role(db, body.role, actor)
    password = generate_password()
    user = User(
        username=username,
        password_hash=hash_password(password),
        role=role.key,
        must_change_password=True,
    )
    db.add(user)
    audit(
        db,
        "user.create",
        actor=actor,
        target=username,
        ip=client_ip(request),
        details={"role": role.name},
    )
    return user, password


def name_taken() -> AppError:
    return AppError(409, "user.exists", "A user with this name already exists")


@router.post(
    "",
    response_model=NewPassword,
    status_code=status.HTTP_201_CREATED,
    summary="Make a user; the password is shown once",
    responses=CONFIRM,
)
async def create_user(
    body: UserIn, request: Request, response: Response, db: Db, actor: SureAdmin
) -> NewPassword:
    user, password = await add_user(db, request, actor, body)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise name_taken() from exc
    await db.refresh(user)
    response.headers["Cache-Control"] = "no-store"
    return NewPassword(user=_out(user, user.role_row, actor), password=password)


@router.put(
    "/{user_id}/role",
    response_model=PanelUserOut,
    summary="Give another role; it counts from the next request on",
    responses=CONFIRM,
)
async def set_role(
    user_id: UserId, body: RoleChoice, request: Request, db: Db, actor: SureAdmin
) -> PanelUserOut:
    user = await _target(db, user_id, actor)
    role = await _role(db, body.role, actor)
    if role.key != user.role:
        await roles.keep_an_admin(db, user)
        before = user.role_row.name
        user.role = role.key
        audit(
            db,
            "user.set_role",
            actor=actor,
            target=user.username,
            ip=client_ip(request),
            details={"from": before, "role": role.name},
        )
    out = _out(user, role, actor)
    await db.commit()
    return out


@router.put(
    "/{user_id}/active",
    response_model=PanelUserOut,
    summary="Disable or enable a user; disabling signs the user out",
    responses={403: {"description": "auth.confirm_password, only to enable"}},
)
async def set_active(
    user_id: UserId,
    body: ActiveIn,
    request: Request,
    db: Db,
    actor: Admin,
    session: Annotated[Session, Depends(current_session)],
) -> PanelUserOut:
    if body.active:
        check_sure(session)
    user = await _target(db, user_id, actor)
    if user.is_active != body.active:
        if not body.active:
            await roles.keep_an_admin(db, user)
        user.is_active = body.active
        audit(
            db,
            "user.enable" if body.active else "user.disable",
            actor=actor,
            target=user.username,
            ip=client_ip(request),
        )
    out = _out(user, user.role_row, actor)
    await db.commit()
    if not body.active:
        await delete_user_sessions(request.app.state.redis, user_id)
    return out


@router.post(
    "/{user_id}/password",
    response_model=NewPassword,
    summary="Make a new password, shown once; the user is signed out",
    responses=CONFIRM,
)
async def new_password(
    user_id: UserId, request: Request, response: Response, db: Db, actor: SureAdmin
) -> NewPassword:
    user = await _target(db, user_id, actor)
    password = generate_password()
    user.password_hash = hash_password(password)
    user.must_change_password = True
    audit(db, "user.set_password", actor=actor, target=user.username, ip=client_ip(request))
    out = _out(user, user.role_row, actor)
    await db.commit()
    await delete_user_sessions(request.app.state.redis, user_id)
    response.headers["Cache-Control"] = "no-store"
    return NewPassword(user=out, password=password)


@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a user; the audit log keeps the name",
    responses=CONFIRM,
)
async def delete_user(user_id: UserId, request: Request, db: Db, actor: SureAdmin) -> None:
    user = await _target(db, user_id, actor)
    await roles.keep_an_admin(db, user)
    audit(
        db,
        "user.delete",
        actor=actor,
        target=user.username,
        ip=client_ip(request),
        details={"role": user.role_row.name},
    )
    await db.delete(user)
    await db.commit()
    await delete_user_sessions(request.app.state.redis, user_id)

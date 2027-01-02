"""Roles of panel users: who may give what to whom.

Nobody gives a right they do not have, and nobody touches a user or a role that may do more than
they may themselves. So only an admin makes an admin. One active admin is always left.
"""

import secrets
import unicodedata
from collections.abc import Iterable

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.errors import AppError
from rpbx.models import PanelRole, Role, User
from rpbx.permissions import GRANTABLE, ROLES, complete, of_role
from rpbx.trunks import FORBIDDEN_LABEL_CHARS

MAX_NOTE = 200


def may_do(role: PanelRole) -> frozenset[str]:
    return of_role(role.key, role.permissions)


def check_within(actor: User, permissions: Iterable[str]) -> None:
    """The actor may do all of this too."""
    if not set(permissions) <= set(actor.permissions):
        raise AppError(
            403, "role.more_than_own", "You cannot give or change rights that you do not have"
        )


def clean_permissions(permissions: Iterable[str]) -> list[str]:
    wanted = set(permissions)
    if not wanted <= GRANTABLE:
        raise AppError(422, "role.invalid_permission", "A role cannot have one of these rights")
    if not wanted:
        raise AppError(422, "role.empty", "Choose at least one section")
    return sorted(complete(wanted))


def _text(value: str) -> str:
    return " ".join(value.split())


async def clean_name(db: AsyncSession, name: str, own_id: int | None = None) -> str:
    name = _text(name)
    if not 1 <= len(name) <= 64 or any(c in FORBIDDEN_LABEL_CHARS for c in name):
        raise AppError(422, "role.invalid_name", 'Name: 1-64 characters, without " < > ; \\')
    other = await db.scalar(
        select(PanelRole.id).where(
            or_(func.lower(PanelRole.name) == func.lower(name), PanelRole.key == name.lower()),
            PanelRole.id != (own_id or 0),
        )
    )
    if other is not None:
        raise AppError(409, "role.exists", f"A role named {name} already exists")
    return name


def clean_note(note: str) -> str:
    note = _text(note)
    if len(note) > MAX_NOTE or any(unicodedata.category(c) == "Cc" for c in note):
        raise AppError(422, "role.invalid_note", f"Note: up to {MAX_NOTE} characters")
    return note


def new_key() -> str:
    return "r" + secrets.token_hex(6)


async def get(db: AsyncSession, key: str, *, lock: bool = False) -> PanelRole:
    query = select(PanelRole).where(PanelRole.key == key)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    role = await db.scalar(query)
    if role is None:
        raise AppError(404, "role.not_found", "This role does not exist")
    return role


async def find(db: AsyncSession, text: str) -> PanelRole | None:
    """By key or by name, as somebody types it."""
    return await db.scalar(
        select(PanelRole)
        .where(or_(PanelRole.key == text, func.lower(PanelRole.name) == func.lower(_text(text))))
        .order_by((PanelRole.key == text).desc())
        .limit(1)
    )


async def one_at_a_time(db: AsyncSession, actor: User) -> None:
    """Before a user or the rights of a role are changed. Changes wait here for each other, by the
    lock that keeps the last admin: two admins who change each other would else wait forever. Who
    was disabled, deleted or lost the right while waiting is too late."""
    await get(db, Role.admin, lock=True)
    now = await db.scalar(
        select(User).where(User.id == actor.id).execution_options(populate_existing=True)
    )
    if now is None or not now.is_active or now.must_change_password:
        raise AppError(401, "auth.not_authenticated", "Login required")
    if "users.manage" not in now.permissions:
        raise AppError(403, "auth.forbidden", "Not allowed for your role")


def check_own(role: PanelRole, actor: User) -> None:
    """``actor`` may change this role."""
    if role.key in ROLES:
        raise AppError(409, "role.fixed", "The roles admin and operator cannot be changed")
    if role.key == actor.role:
        raise AppError(409, "role.own", "You cannot change your own role")
    check_within(actor, may_do(role))


async def keep_an_admin(db: AsyncSession, user: User) -> None:
    """Call it before ``user`` is disabled or gets another role. Until the end of the transaction
    nobody else gets past it, so two admins cannot remove each other at the same moment."""
    if user.role != Role.admin or not user.is_active:
        return
    await get(db, Role.admin, lock=True)
    others = await db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.role == Role.admin, User.is_active, User.id != user.id)
    )
    if not others:
        raise AppError(409, "user.last_admin", "The last active admin must stay one")

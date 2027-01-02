"""Roles of panel users (who manages users; see rpbx.roles for the rules)."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import roles
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require, require_sure
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import PanelRole, User
from rpbx.permissions import GRANTABLE, ROLES

router = APIRouter(prefix="/roles", tags=["roles"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require("users.manage"))]
SureAdmin = Annotated[User, Depends(require_sure("users.manage"))]
Key = Annotated[str, Path(pattern=r"^[a-z0-9]{1,16}$")]


class RoleIn(BaseModel):
    name: str = Field(max_length=200, examples=["Front desk"])
    note: str = Field(default="", max_length=1000)
    permissions: list[Annotated[str, Field(max_length=32)]] = Field(
        max_length=100,
        description="Seeing a section comes by itself with changing it or its secrets",
        examples=[["dashboard.view", "voicemail.listen"]],
    )


class RoleOut(BaseModel):
    key: str
    name: str = Field(description="admin and operator are named by the panel")
    note: str
    fixed: bool = Field(description="admin and operator: cannot be changed or deleted")
    permissions: list[str]
    users: int = Field(description="Users with this role, also disabled ones")
    may_change: bool = Field(description="You may change or delete it")
    created_at: datetime
    updated_at: datetime


class RolesOut(BaseModel):
    roles: list[RoleOut]
    grantable: list[str] = Field(description="Permissions that you can give to a role")


def _out(role: PanelRole, users: int, actor: User) -> RoleOut:
    permissions = roles.may_do(role)
    fixed = role.key in ROLES
    return RoleOut(
        key=role.key,
        name=role.name,
        note=role.note,
        fixed=fixed,
        permissions=sorted(permissions),
        users=users,
        may_change=not fixed and role.key != actor.role and permissions <= set(actor.permissions),
        created_at=role.created_at,
        updated_at=role.updated_at,
    )


async def _users(db: AsyncSession, role: PanelRole) -> int:
    return await db.scalar(select(func.count(User.id)).where(User.role == role.key)) or 0


async def _save(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:  # somebody was faster
        await db.rollback()
        raise AppError(409, "role.exists", "A role with this name already exists") from exc


@router.get("", response_model=RolesOut, summary="Roles, and what you can give to one")
async def list_roles(db: Db, user: Admin) -> RolesOut:
    counts = dict(
        map(tuple, await db.execute(select(User.role, func.count(User.id)).group_by(User.role)))
    )
    rows = (await db.scalars(select(PanelRole).order_by(func.lower(PanelRole.name)))).all()
    rows = sorted(rows, key=lambda r: list(ROLES).index(r.key) if r.key in ROLES else len(ROLES))
    return RolesOut(
        roles=[_out(r, counts.get(r.key, 0), user) for r in rows],
        grantable=sorted(GRANTABLE.intersection(user.permissions)),
    )


@router.post("", response_model=RoleOut, status_code=status.HTTP_201_CREATED, summary="Make a role")
async def create_role(body: RoleIn, request: Request, db: Db, user: Admin) -> RoleOut:
    permissions = roles.clean_permissions(body.permissions)
    roles.check_within(user, permissions)
    role = PanelRole(
        key=roles.new_key(),
        name=await roles.clean_name(db, body.name),
        note=roles.clean_note(body.note),
        permissions=permissions,
    )
    db.add(role)
    audit(
        db,
        "role.create",
        actor=user,
        target=f"role:{role.key}",
        ip=client_ip(request),
        details={"name": role.name, "permissions": permissions},
    )
    await _save(db)
    await db.refresh(role)
    return _out(role, 0, user)


@router.put(
    "/{key}",
    response_model=RoleOut,
    summary="Change a role; it counts from the next request on",
    responses={403: {"description": "auth.confirm_password: POST /api/auth/confirm first"}},
)
async def update_role(key: Key, body: RoleIn, request: Request, db: Db, user: SureAdmin) -> RoleOut:
    await roles.one_at_a_time(db, user)
    role = await roles.get(db, key, lock=True)
    roles.check_own(role, user)
    before = {"name": role.name, "note": role.note, "permissions": sorted(role.permissions)}
    after = {
        "name": await roles.clean_name(db, body.name, role.id),
        "note": roles.clean_note(body.note),
        "permissions": roles.clean_permissions(body.permissions),
    }
    roles.check_within(user, after["permissions"])
    changed = {k: {"from": before[k], "to": after[k]} for k in after if before[k] != after[k]}
    if changed:
        for field, value in after.items():
            setattr(role, field, value)
        audit(
            db,
            "role.update",
            actor=user,
            target=f"role:{key}",
            ip=client_ip(request),
            details={"role": after["name"], **changed},
        )
        await _save(db)
        await db.refresh(role)
    return _out(role, await _users(db, role), user)


@router.delete(
    "/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a role; refused while a user has it",
)
async def delete_role(key: Key, request: Request, db: Db, user: Admin) -> Response:
    # Giving a user this role waits for the lock, and then finds no role.
    role = await roles.get(db, key, lock=True)
    roles.check_own(role, user)
    if await _users(db, role):
        raise AppError(409, "role.in_use", "Users have this role; give them another one first")
    audit(
        db,
        "role.delete",
        actor=user,
        target=f"role:{key}",
        ip=client_ip(request),
        details={"name": role.name, "permissions": sorted(role.permissions)},
    )
    await db.delete(role)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

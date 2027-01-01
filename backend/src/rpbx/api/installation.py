"""Which installation this is: its name, and whether it is only a test."""

import re
import socket
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import networks
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import AppSetting, User

router = APIRouter(tags=["installation"])

NAME_KEY = "installation.name"
MAX_NAME = 40
# Control characters, line breaks, and marks that turn the direction of the text around it.
_FORBIDDEN = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]")

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("settings.view"))]
Admin = Annotated[User, Depends(require("system.settings"))]


class PublicInstallation(BaseModel):
    name: str = Field(description="Name given by an admin; empty when there is none")
    test: bool = Field(description="A test installation, by RPBX_TEST_INSTALLATION in .env")


class Installation(PublicInstallation):
    host_name: str = Field(description="Name of the server itself, only after signing in")


class InstallationIn(BaseModel):
    name: str = Field(description="Empty: no name", max_length=400)


async def _name(db: AsyncSession) -> str:
    value = await db.scalar(select(AppSetting.value).where(AppSetting.key == NAME_KEY))
    return value if isinstance(value, str) else ""


async def _full(request: Request, db: AsyncSession) -> Installation:
    test = request.app.state.settings.test_installation
    return Installation(name=await _name(db), test=test, host_name=socket.gethostname())


@router.get("/installation", summary="Name and test mark, for the sign-in page")
async def public(request: Request, db: Db) -> PublicInstallation:
    """Without signing in: no version, no address, and not the name of the server."""
    return PublicInstallation(
        name=await _name(db), test=request.app.state.settings.test_installation
    )


@router.get("/settings/installation", summary="Name of this installation and of its server")
async def read(request: Request, db: Db, _user: Viewer) -> Installation:
    return await _full(request, db)


@router.put("/settings/installation", summary="Give this installation a name (admin)")
async def change(body: InstallationIn, request: Request, db: Db, user: Admin) -> Installation:
    name = body.name.strip()
    if len(name) > MAX_NAME or _FORBIDDEN.search(name):
        raise AppError(422, "installation.invalid_name", f"At most {MAX_NAME} letters, one line")
    await networks.lock(db)
    before = await _name(db)
    if name != before:
        await networks.store(db, NAME_KEY, name or None)
        audit(
            db,
            "settings.update",
            actor=user,
            target="installation",
            ip=client_ip(request),
            details={"name": {"from": before, "to": name}},
        )
    await db.commit()
    return await _full(request, db)

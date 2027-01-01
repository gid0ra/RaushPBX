"""Functions on the host, through the optional host service (rpbx.hostd)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import hostd
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.models import User

router = APIRouter(prefix="/host", tags=["host"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("settings.view"))]
Admin = Annotated[User, Depends(require("system.settings"))]


class HostOut(BaseModel):
    available: bool = Field(description="Whether the host service is installed and answers")
    commands: list[str]


class HostInfoOut(BaseModel):
    hostname: str
    os: str
    kernel: str
    uptime_seconds: int
    disk_total_bytes: int
    disk_free_bytes: int
    reboot_required: bool


@router.get("", response_model=HostOut, summary="Is the host service available?")
async def get_host(request: Request, _user: Viewer) -> HostOut:
    commands = await hostd.commands(request.app.state.settings)
    return HostOut(available=commands is not None, commands=commands or [])


@router.post("/info", response_model=HostInfoOut, summary="Details of the server (admin; audited)")
async def host_info(request: Request, db: Db, user: Admin) -> HostInfoOut:
    settings = request.app.state.settings
    result = await hostd.run(db, settings, "host.info", {}, actor=user, ip=client_ip(request))
    return HostInfoOut(**result)

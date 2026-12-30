"""New releases (deploy/update), through the host service. Nothing installs by itself."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import __version__, hostd
from rpbx.asterisk.ami import AmiError
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.models import User

router = APIRouter(prefix="/update", tags=["update"])

Db = Annotated[AsyncSession, Depends(get_db)]
Admin = Annotated[User, Depends(require("system.manage"))]

RUNNING = ("prepare", "switch", "check", "commit", "rollback")


class ReleaseOut(BaseModel):
    version: str
    notes: str


class UpdateOut(BaseModel):
    version: str = Field(description="The running version")
    unavailable: str | None = Field(
        description="Why updates from the panel do not work here: no_service, not_installed, "
        "no_keys or managed_by_git"
    )
    running: bool = Field(description="A check or an update was asked for or is running")
    state: str | None = Field(
        description="Step of the running update, or how the last one ended: done, failed or "
        "rolled_back"
    )
    target: str | None
    error: str | None = Field(description="Why the last update failed or was rolled back")
    detail: str | None
    checked: float | None = Field(description="When a new release was looked for (Unix time)")
    check_error: str | None
    latest: ReleaseOut | None = Field(description="A release newer than the running version")
    auto_check: bool | None = Field(
        description="The server looks for a new release at GitHub once a day; null: nobody was "
        "asked yet, so it does not"
    )
    active_calls: int | None = Field(description="Calls that an update would end; null: unknown")


class AutoIn(BaseModel):
    enabled: bool


class InstallIn(BaseModel):
    version: str = Field(pattern=r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$")


def _numbers(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(n) for n in version.split("."))
    except ValueError:
        return ()


async def _active_calls(request: Request) -> int | None:
    ami = request.app.state.ami
    if ami is None:
        return None
    try:
        return await ami.active_calls()
    except AmiError:
        return None


@router.get("", response_model=UpdateOut, summary="New release and progress of an update (admin)")
async def get_update(request: Request, _user: Admin) -> UpdateOut:
    answer = await hostd.update_status(request.app.state.settings)
    status: dict[str, Any] = answer.get("status") or {}
    latest = status.get("latest")
    if latest and _numbers(latest["version"]) <= _numbers(__version__):
        latest = None
    return UpdateOut(
        version=__version__,
        unavailable=answer.get("unavailable"),
        running=bool(answer.get("requested")) or status.get("state") in RUNNING,
        latest=latest,
        auto_check=answer.get("auto_check"),
        active_calls=await _active_calls(request),
        **{k: status.get(k) for k in ("state", "target", "error", "detail", "checked",
                                      "check_error")},
    )  # fmt: skip


@router.post("/check", status_code=202, summary="Look for a new release (admin; audited)")
async def check(request: Request, db: Db, user: Admin) -> None:
    settings = request.app.state.settings
    await hostd.run(db, settings, "update.check", {}, actor=user, ip=client_ip(request))


@router.post("/auto", status_code=204, summary="Daily look for a release (admin; audited)")
async def auto(request: Request, body: AutoIn, db: Db, user: Admin) -> None:
    settings, args = request.app.state.settings, {"enabled": body.enabled}
    await hostd.run(db, settings, "update.auto", args, actor=user, ip=client_ip(request))


@router.post("/install", status_code=202, summary="Install a release (admin; audited)")
async def install(request: Request, body: InstallIn, db: Db, user: Admin) -> None:
    settings = request.app.state.settings
    args = {"version": body.version, "user": user.username}
    await hostd.run(db, settings, "update.install", args, actor=user, ip=client_ip(request))

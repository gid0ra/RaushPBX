"""Numbers and names of everything a call can go to or come from.

Pages of one section name things of other sections: a queue has extensions as members, a route has
office hours. Who may see one section gets these names, and nothing else about the others.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.auth.deps import require
from rpbx.deps import get_session as get_db
from rpbx.models import CallQueue, Extension, Menu, RingGroup, Schedule, Sound, Trunk, User
from rpbx.permissions import AREAS

router = APIRouter(prefix="/names", tags=["names"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("reports.view", *(f"{area}.view" for area in AREAS)))]


class _Row(BaseModel):
    model_config = {"from_attributes": True}


class ExtensionName(_Row):
    number: str
    display_name: str
    enabled: bool
    voicemail: bool
    limited: bool = Field(description="Not everybody may call it, so it cannot be in a queue")


class NumberName(_Row):
    number: str
    name: str


class TrunkName(_Row):
    name: str = Field(description="Id of the trunk")
    label: str


class ScheduleName(_Row):
    id: int
    name: str


class SoundName(_Row):
    id: int
    label: str
    duration_ms: int | None


class Names(BaseModel):
    extensions: list[ExtensionName]
    menus: list[NumberName]
    groups: list[NumberName]
    queues: list[NumberName]
    trunks: list[TrunkName]
    schedules: list[ScheduleName]
    sounds: list[SoundName]


@router.get("", response_model=Names, summary="Names for choices and lists, without settings")
async def names(db: Db, _user: Viewer) -> Names:
    async def rows(out: type[_Row], table, order) -> list:
        columns = (getattr(table, name) for name in out.model_fields)
        return [out.model_validate(r) for r in await db.execute(select(*columns).order_by(order))]

    return Names(
        extensions=await rows(ExtensionName, Extension, Extension.number),
        menus=await rows(NumberName, Menu, Menu.number),
        groups=await rows(NumberName, RingGroup, RingGroup.number),
        queues=await rows(NumberName, CallQueue, CallQueue.number),
        trunks=await rows(TrunkName, Trunk, Trunk.name),
        schedules=await rows(ScheduleName, Schedule, Schedule.name),
        sounds=await rows(SoundName, Sound, Sound.label),
    )

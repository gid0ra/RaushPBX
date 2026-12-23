"""Voice menus (IVR): admin manages, operator reads."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import menus
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.call_settings import inbound_default
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import Extension, Menu, User
from rpbx.trunks import validate_label

router = APIRouter(prefix="/menus", tags=["voice menus"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]
Number = Annotated[str, Path(pattern=r"^[0-9]{1,8}$")]


class Destination(BaseModel):
    type: Literal["extension", "menu", "hangup", "repeat"]
    target: str | None = Field(default=None, max_length=8, description="Extension or menu number")


class Option(Destination):
    key: str = Field(max_length=1, description="0-9, * or #")


class MenuIn(BaseModel):
    name: str = Field(max_length=200, examples=["Main menu"])
    greeting_sound_id: int | None = None
    invalid_sound_id: int | None = Field(
        default=None, description="Played after a wrong key or no key"
    )
    timeout: int = Field(default=5, description="Seconds to wait for a key after the greeting")
    tries: int = Field(default=3, description="How often the greeting is played")
    direct_dial: bool = Field(default=False, description="Callers may dial an extension number")
    options: list[Option] = Field(default_factory=list, max_length=12)
    fallback: Destination = Field(
        default_factory=lambda: Destination(type="hangup"),
        description="After the last try without a valid key",
    )


class MenuCreate(MenuIn):
    number: str = Field(max_length=8, examples=["2000"])


class MenuOut(MenuCreate):
    created_at: datetime
    updated_at: datetime


def _out(m: Menu) -> MenuOut:
    return MenuOut(
        number=m.number,
        name=m.name,
        greeting_sound_id=m.greeting_sound_id,
        invalid_sound_id=m.invalid_sound_id,
        timeout=m.timeout,
        tries=m.tries,
        direct_dial=m.direct_dial,
        options=[Option(**o) for o in m.options],
        fallback=Destination(**m.fallback),
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


async def _get(db: AsyncSession, number: str) -> Menu:
    menu = await db.scalar(select(Menu).where(Menu.number == number))
    if menu is None:
        raise AppError(404, "menu.not_found", f"Voice menu {number} not found")
    return menu


async def _apply_body(db: AsyncSession, menu: Menu, body: MenuIn) -> dict:
    """Validate ``body`` and copy it into ``menu``. Returns what is audited."""
    options = menus.clean_options([o.model_dump() for o in body.options])
    fallback = menus.clean_destination(body.fallback.model_dump(), allow_repeat=False)
    for dest in [*options, fallback]:
        await menus.check_destination(db, dest, own_menu=menu.number)
    menu.name = validate_label(body.name)
    menu.greeting_sound_id = await menus.check_sound(db, body.greeting_sound_id)
    menu.invalid_sound_id = await menus.check_sound(db, body.invalid_sound_id)
    menu.timeout = menus.validate_range(
        body.timeout, menus.TIMEOUT_MIN, menus.TIMEOUT_MAX, "menu.invalid_timeout", "Wait"
    )
    menu.tries = menus.validate_range(
        body.tries, menus.TRIES_MIN, menus.TRIES_MAX, "menu.invalid_tries", "Tries"
    )
    menu.direct_dial = body.direct_dial
    menu.options = options
    menu.fallback = fallback
    return {
        "name": menu.name,
        "greeting_sound_id": menu.greeting_sound_id,
        "options": options,
        "fallback": fallback,
    }


@router.get("", response_model=list[MenuOut], summary="List voice menus")
async def list_menus(db: Db, _user: Viewer) -> list[MenuOut]:
    return [_out(m) for m in await db.scalars(select(Menu).order_by(Menu.number))]


@router.post(
    "",
    response_model=MenuOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a voice menu (admin)",
)
async def create_menu(body: MenuCreate, request: Request, db: Db, user: Admin) -> MenuOut:
    number = menus.validate_number(body.number)
    if await db.scalar(select(Menu.id).where(Menu.number == number)):
        raise AppError(409, "menu.exists", f"Voice menu {number} already exists")
    if await db.scalar(select(Extension.id).where(Extension.number == number)):
        raise AppError(409, "menu.exists", f"{number} is an extension")
    menu = Menu(number=number)
    details = await _apply_body(db, menu, body)
    db.add(menu)
    audit(db, "menu.create", actor=user, target=f"menu:{number}", ip=client_ip(request),
          details=details)  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(menu)
    return _out(menu)


@router.get("/{number}", response_model=MenuOut, summary="One voice menu")
async def get_menu(number: Number, db: Db, _user: Viewer) -> MenuOut:
    return _out(await _get(db, number))


@router.put("/{number}", response_model=MenuOut, summary="Change a voice menu (admin)")
async def update_menu(
    number: Number, body: MenuIn, request: Request, db: Db, user: Admin
) -> MenuOut:
    menu = await _get(db, number)
    details = await _apply_body(db, menu, body)
    audit(db, "menu.update", actor=user, target=f"menu:{number}", ip=client_ip(request),
          details=details)  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(menu)
    return _out(menu)


@router.delete(
    "/{number}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a voice menu (admin); refused while another menu leads to it",
)
async def delete_menu(number: Number, request: Request, db: Db, user: Admin) -> Response:
    menu = await _get(db, number)
    users = await menus.menus_using_menu(db, number)
    if users:
        raise AppError(
            409, "menu.in_use", f"Voice menu {number} is used by menu {', '.join(users)}"
        )
    dids = await menus.inbound_using_menu(db, number)
    if dids:
        raise AppError(
            409, "menu.in_use", f"Voice menu {number} is used by inbound route {', '.join(dids)}"
        )
    if await inbound_default(db) == {"type": "menu", "target": number}:
        raise AppError(
            409, "menu.in_use", f"Voice menu {number} is the destination for other inbound calls"
        )
    await db.delete(menu)
    audit(db, "menu.delete", actor=user, target=f"menu:{number}", ip=client_ip(request))
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

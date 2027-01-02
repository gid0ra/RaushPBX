"""The step-by-step form for a new extension: person, extension and phone in one transaction.

Everything or nothing: each part asks for the same right as its own page, and one error leaves
nothing behind. ``request_id`` is made by the form: the same request sent again (a second click, an
answer that was lost) makes nothing twice. Registered before the /{number} routes.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import phones
from rpbx.api.asterisk import request_apply
from rpbx.api.extensions import (
    ExtensionCreate,
    ExtensionOut,
    add_extension,
    number_taken,
)
from rpbx.api.phones import CISCO_79XX, PhoneCreate, add_phone, give_extension
from rpbx.api.users import UserIn, add_user, name_taken
from rpbx.asterisk.apply import Applier
from rpbx.asterisk.ari import AriError
from rpbx.auth.deps import check_sure, current_session, need, require
from rpbx.auth.sessions import Session
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.extensions import (
    SHORT_SIP_PASSWORD_LENGTH,
    SIP_PASSWORD_LENGTH,
    departments,
    free_number,
)
from rpbx.models import Extension, Phone, User

router = APIRouter(prefix="/extensions", tags=["extensions"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("extensions.view"))]
Admin = Annotated[User, Depends(require("extensions.manage"))]

# Two of these requests wait for each other, so the second one sees what the first has made.
LOCK = "rpbx.extension_setup"


class NewPhone(BaseModel):
    mac: str = Field(max_length=20, examples=["00:15:65:AB:CD:EF"])
    vendor: str = Field(max_length=32, examples=["grandstream"])
    model: str = Field(default="", max_length=64, examples=["GXP1625"])


class SetupIn(BaseModel):
    request_id: UUID = Field(description="Made by the form; the same one makes nothing twice")
    number: str = Field(max_length=8, examples=["1010"])
    display_name: str = Field(max_length=200, examples=["Reception"])
    department: str = Field(default="", max_length=200)
    call_permission: str = Field(default="national", max_length=16)
    voicemail: bool = False
    new_phone: NewPhone | None = Field(default=None, description="Needs phones.manage")
    listed_phone: str | None = Field(
        default=None,
        max_length=20,
        description="MAC of a phone in the list that has no extension. Needs phones.manage",
    )
    user: UserIn | None = Field(
        default=None, description="A user of the panel. Needs users.manage and a fresh password"
    )


class SetupUser(BaseModel):
    username: str
    password: str | None = Field(
        description="Shown only now; null when the request was sent again: then make a new one"
    )


class SetupOut(BaseModel):
    extension: ExtensionOut
    phone: str | None = Field(description="MAC of the phone")
    user: SetupUser | None
    repeated: bool = Field(description="This request had made the extension before")


class NumberOut(BaseModel):
    number: str | None = Field(description="null = every number is in use")
    lowest: int
    highest: int


class ActiveOut(BaseModel):
    active: bool | None = Field(
        description="Asterisk knows the extension; null = Asterisk cannot be asked"
    )


@router.get(
    "/free-number", response_model=NumberOut, summary="The lowest extension number not in use"
)
async def get_free_number(request: Request, db: Db, _user: Admin) -> NumberOut:
    low, high = request.app.state.settings.extension_min, request.app.state.settings.extension_max
    return NumberOut(number=await free_number(db, low, high), lowest=low, highest=high)


@router.get("/departments", response_model=list[str], summary="Departments in use")
async def list_departments(db: Db, _user: Viewer) -> list[str]:
    return await departments(db)


def _conflict(exc: IntegrityError, body: SetupIn) -> AppError | None:
    """Another page was faster, after our own checks."""
    text = str(exc.orig)
    if "uq_extensions_number" in text:
        return number_taken(body.number.strip())
    if "uq_phones_mac" in text:
        return AppError(409, "phone.exists", "This phone already exists")
    if "pk_phone_accounts" in text or "uq_phone_accounts_extension" in text:
        return AppError(409, "phone.has_extension", "This phone has an extension already")
    if "uq_users_username" in text:
        return name_taken()
    return None


async def _made_before(db: AsyncSession, key: str, body: SetupIn) -> SetupOut | None:
    ext = await db.scalar(select(Extension).where(Extension.setup_request == key))
    if ext is None:
        return None
    username = body.user.username.strip().lower() if body.user else None
    known = username and await db.scalar(select(User.id).where(User.username == username))
    return SetupOut(
        extension=ExtensionOut.model_validate(ext),
        phone=await phones.phone_of_extension(db, ext.number),
        user=SetupUser(username=username, password=None) if username and known else None,
        repeated=True,
    )


async def _short_password(db: AsyncSession, body: SetupIn) -> bool:
    """Older Cisco phones refuse long passwords."""
    if body.new_phone:
        return phones.validate_vendor(body.new_phone.vendor) == CISCO_79XX
    if body.listed_phone:
        mac = phones.normalize_mac(body.listed_phone)
        return await db.scalar(select(Phone.vendor).where(Phone.mac == mac)) == CISCO_79XX
    return False


@router.post(
    "/setup",
    response_model=SetupOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create an extension with its phone and a user of the panel, all or nothing",
    responses={
        200: {"model": SetupOut, "description": "This request had been carried out before"},
        403: {"description": "auth.confirm_password, only with a user"},
    },
)
async def set_up_extension(
    body: SetupIn,
    request: Request,
    response: Response,
    db: Db,
    actor: Admin,
    session: Annotated[Session, Depends(current_session)],
) -> SetupOut:
    if body.new_phone and body.listed_phone:
        raise AppError(422, "phone.only_one", "Either a new phone or one of the list")
    if body.new_phone or body.listed_phone:
        need(actor, "phones.manage")
    if body.user:
        need(actor, "users.manage")
        check_sure(session)
    response.headers["Cache-Control"] = "no-store"

    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(LOCK))))
    key = f"{actor.id}:{body.request_id}"
    if before := await _made_before(db, key, body):
        response.status_code = status.HTTP_200_OK
        return before

    short = await _short_password(db, body)
    password = None
    try:
        # The user first: it waits for changes of users and looks at the actor's rights again.
        if body.user:
            user, password = await add_user(db, request, actor, body.user)
            await db.flush()
        ext, _ = await add_extension(
            db,
            request,
            actor,
            ExtensionCreate(
                number=body.number,
                display_name=body.display_name,
                department=body.department,
                call_permission=body.call_permission,
                voicemail=body.voicemail,
            ),
            password_length=SHORT_SIP_PASSWORD_LENGTH if short else SIP_PASSWORD_LENGTH,
            setup_request=key,
        )
        await db.flush()
        phone = None
        if body.new_phone:
            sent = body.new_phone
            phone = await add_phone(
                db,
                request,
                actor,
                PhoneCreate(
                    mac=sent.mac, vendor=sent.vendor, model=sent.model, extension=ext.number
                ),
            )
        elif body.listed_phone:
            phone = await give_extension(db, request, actor, body.listed_phone, ext.number)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if conflict := _conflict(exc, body):
            raise conflict from None
        raise
    request_apply(request)
    await db.refresh(ext)
    return SetupOut(
        extension=ExtensionOut.model_validate(ext),
        phone=phone.mac if phone else None,
        user=SetupUser(username=user.username, password=password) if body.user else None,
        repeated=False,
    )


@router.get(
    "/{number}/active",
    response_model=ActiveOut,
    summary="Has Asterisk taken over this extension?",
)
async def is_active(number: str, request: Request, db: Db, _user: Viewer) -> ActiveOut:
    if await db.scalar(select(Extension.id).where(Extension.number == number)) is None:
        raise AppError(404, "extension.not_found", f"Extension {number} does not exist")
    applier: Applier | None = getattr(request.app.state, "applier", None)
    if applier is None:
        return ActiveOut(active=None)
    try:
        return ActiveOut(active=await applier.ari.endpoint_configured(number))
    except AriError:
        return ActiveOut(active=None)

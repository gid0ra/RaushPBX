"""Call queues: admin manages, operator reads."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import callers, menus, music, queues, ready_music, ring_groups, survey
from rpbx.api.asterisk import request_apply
from rpbx.api.menus import Destination
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.config import Settings
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.extensions import validate_recording
from rpbx.models import CallQueue, User
from rpbx.trunks import validate_label

router = APIRouter(prefix="/queues", tags=["queues"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("queues.view"))]
Admin = Annotated[User, Depends(require("queues.manage"))]
Number = Annotated[str, Path(pattern=r"^[0-9]{1,8}$")]
Announce = Literal["off", "busy", "always"]
Strategy = Literal["ringall", "linear", "rrmemory", "leastrecent", "fewestcalls", "random"]


class QueueIn(BaseModel):
    name: str = Field(max_length=200, examples=["Support"])
    members: list[str] = Field(max_length=50, description="Extension numbers (order: linear)")
    strategy: Strategy = Field(
        default="ringall",
        description="ringall: all free members; linear: in order; rrmemory: take turns; "
        "leastrecent / fewestcalls: the member idle longest / with fewest calls; random",
    )
    ring_time: int = Field(default=20, description="Seconds a member rings on each try (5-120)")
    max_wait: int = Field(default=300, description="Seconds before the fallback (10-3600)")
    max_callers: int = Field(default=0, description="Callers waiting at most (0 = no limit)")
    wrapup_time: int = Field(default=0, description="Seconds of rest after a call (0-300)")
    music: bool = Field(default=True, description="Music on hold; off: callers hear ringing")
    music_id: int | None = Field(
        default=None,
        ge=1,
        le=999_999_999,
        description="Which music (see /api/music); null: the standard music. Without this field a "
        "change keeps what was chosen",
    )
    announce: Announce | None = Field(
        default=None,
        description="Tell callers their place: off; busy: only while no member is free; always: "
        "also before a free member rings. Without it announce_position counts",
    )
    announce_position: bool | None = Field(
        default=None, deprecated=True, description="Before v0.10: false = off, true = busy"
    )
    recording: str | None = Field(
        default=None,
        max_length=16,
        description="Recording of its calls: default (the main switch), always, ask (key code) or "
        "never. Without it a change keeps what was chosen",
    )
    survey: bool | None = Field(
        default=None,
        description="Ask callers from outside for a score from 1 to 5 after the call; also needs "
        "the main switch in /api/settings/calls. Without it a change keeps what was chosen",
    )
    fallback: Destination = Field(
        default_factory=lambda: Destination(type="hangup"),
        description="After the longest wait, when the queue is full, or when no member can "
        "take calls",
    )


class QueueCreate(QueueIn):
    number: str = Field(max_length=8, examples=["2200"])


class QueueOut(QueueCreate):
    announce: Announce
    announce_position: bool = Field(deprecated=True)
    recording: str
    survey: bool
    created_at: datetime
    updated_at: datetime


def _out(q: CallQueue) -> QueueOut:
    return QueueOut(
        number=q.number,
        name=q.name,
        members=list(q.members),
        strategy=q.strategy,  # type: ignore[arg-type]
        ring_time=q.ring_time,
        max_wait=q.max_wait,
        max_callers=q.max_callers,
        wrapup_time=q.wrapup_time,
        music=q.music,
        music_id=q.music_id,
        announce=q.announce,  # type: ignore[arg-type]
        announce_position=q.announce != "off",
        recording=q.recording,
        survey=q.survey,
        fallback=Destination(**q.fallback),
        created_at=q.created_at,
        updated_at=q.updated_at,
    )


async def _get(db: AsyncSession, number: str) -> CallQueue:
    queue = await db.scalar(select(CallQueue).where(CallQueue.number == number))
    if queue is None:
        raise AppError(404, "queue.not_found", f"Queue {number} not found")
    return queue


def _tunes(request: Request) -> tuple[ready_music.Tune, ...]:
    return ready_music.installed(request.app.state.settings.music_dir)


def _announce(queue: CallQueue, body: QueueIn) -> str:
    if body.announce is not None:
        return body.announce
    if not body.announce_position:
        return "off"
    # An older program that saves a queue keeps "always".
    return "always" if queue.announce == "always" else "busy"


async def _apply_body(
    db: AsyncSession,
    user: User,
    queue: CallQueue,
    body: QueueIn,
    tunes: tuple[ready_music.Tune, ...],
    settings: Settings,
) -> dict:
    fallback = menus.clean_destination(body.fallback.model_dump(), allow_repeat=False)
    if fallback == {"type": "queue", "target": queue.number}:
        raise AppError(422, "queue.fallback_self", "A queue cannot fall back to itself")
    await menus.check_destination(db, fallback)
    queue.name = validate_label(body.name)
    members = await ring_groups.clean_members(db, body.members)
    await callers.check_members(db, members)
    queue.members = members
    queue.strategy = queues.validate_strategy(body.strategy)
    queue.ring_time = queues.validate_range("ring_time", body.ring_time, queues.RING_TIME)
    queue.max_wait = queues.validate_range("max_wait", body.max_wait, queues.MAX_WAIT)
    queue.max_callers = queues.validate_range("max_callers", body.max_callers, queues.MAX_CALLERS)
    queue.wrapup_time = queues.validate_range("wrapup_time", body.wrapup_time, queues.WRAPUP_TIME)
    queue.music = body.music
    if "music_id" in body.model_fields_set and body.music_id != queue.music_id:
        queue.music_id = await music.choose(db, body.music_id, [t.id for t in tunes])
    queue.announce = _announce(queue, body)
    queue.fallback = fallback
    if body.recording is not None:
        recording = validate_recording(body.recording)
        if recording != (queue.recording or "default"):
            need(user, "recordings.settings")
        queue.recording = recording
    elif queue.recording is None:  # a new one
        queue.recording = "default"
    if body.survey and not queue.survey:
        await survey.check_voice(db, settings)
    queue.survey = bool(queue.survey if body.survey is None else body.survey)
    changed = {
        "members": queue.members,
        "music_id": queue.music_id,
        "announce": queue.announce,
        "fallback": fallback,
        "recording": queue.recording,
        "survey": queue.survey,
    }
    return body.model_dump(exclude={"fallback", "announce_position"}) | changed


@router.get("", response_model=list[QueueOut], summary="List call queues")
async def list_queues(db: Db, _user: Viewer) -> list[QueueOut]:
    return [_out(q) for q in await db.scalars(select(CallQueue).order_by(CallQueue.number))]


@router.post(
    "",
    response_model=QueueOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a call queue (admin)",
)
async def create_queue(body: QueueCreate, request: Request, db: Db, user: Admin) -> QueueOut:
    number = queues.validate_number(body.number)
    if await db.scalar(select(CallQueue.id).where(CallQueue.number == number)):
        raise AppError(409, "queue.exists", f"Queue {number} already exists")
    tunes = _tunes(request)
    queue = CallQueue(number=number, music_id=await ready_music.for_new_queue(db, tunes))
    details = await _apply_body(db, user, queue, body, tunes, request.app.state.settings)
    db.add(queue)
    audit(db, "queue.create", actor=user, target=f"queue:{number}", ip=client_ip(request),
          details=details)  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(queue)
    return _out(queue)


@router.get("/{number}", response_model=QueueOut, summary="One call queue")
async def get_queue(number: Number, db: Db, _user: Viewer) -> QueueOut:
    return _out(await _get(db, number))


@router.put("/{number}", response_model=QueueOut, summary="Change a call queue (admin)")
async def update_queue(
    number: Number, body: QueueIn, request: Request, db: Db, user: Admin
) -> QueueOut:
    queue = await _get(db, number)
    details = await _apply_body(db, user, queue, body, _tunes(request), request.app.state.settings)
    audit(db, "queue.update", actor=user, target=f"queue:{number}", ip=client_ip(request),
          details=details)  # fmt: skip
    await db.commit()
    request_apply(request)
    await db.refresh(queue)
    return _out(queue)


@router.delete(
    "/{number}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a call queue (admin); refused while something sends calls to it",
)
async def delete_queue(number: Number, request: Request, db: Db, user: Admin) -> Response:
    queue = await _get(db, number)
    users = await ring_groups.destination_users(db, "queue", number, skip_queue=number)
    if users:
        raise AppError(409, "queue.in_use", f"Queue {number} is used by {', '.join(users)}")
    await db.delete(queue)
    audit(db, "queue.delete", actor=user, target=f"queue:{number}", ip=client_ip(request))
    await db.commit()
    request_apply(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

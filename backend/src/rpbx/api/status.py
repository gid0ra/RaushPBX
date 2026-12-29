from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import status as st
from rpbx.asterisk.render import TRUNK_PREFIX
from rpbx.auth.deps import require
from rpbx.deps import get_session as get_db
from rpbx.models import CallQueue, Extension, Trunk, User

router = APIRouter(prefix="/status", tags=["status"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("dashboard.view"))]


class AsteriskOut(BaseModel):
    state: Literal["up", "down", "unconfigured"]
    error: str | None = None
    version: str | None = None
    started_at: datetime | None = None
    last_reload_at: datetime | None = None
    uptime_seconds: int | None = None


class ExtensionCounts(BaseModel):
    total: int
    enabled: int
    online: int | None


class StatusOut(BaseModel):
    asterisk: AsteriskOut
    extensions: ExtensionCounts
    checked_at: datetime


class ContactOut(BaseModel):
    ip: str | None
    port: int | None
    user_agent: str | None
    status: str
    rtt_ms: float | None
    expires_at: datetime | None


class ExtensionStatusOut(BaseModel):
    number: str
    display_name: str
    enabled: bool
    state: st.ExtensionState
    contacts: list[ContactOut]


class ExtensionStatusList(BaseModel):
    asterisk_state: Literal["up", "down", "unconfigured"]
    error: str | None
    items: list[ExtensionStatusOut]
    checked_at: datetime


def _sources(request: Request):
    state = request.app.state
    return getattr(state, "status_info_source", None), getattr(state, "status_contact_source", None)


async def _per_extension(request: Request, db: AsyncSession):
    settings = request.app.state.settings
    _, contact_source = _sources(request)
    contacts = await st.contacts_status(
        request.app.state.redis, contact_source, settings.status_cache_seconds
    )
    by_aor: dict[str, list[dict]] = defaultdict(list)
    for c in contacts["contacts"]:
        by_aor[c["aor"]].append(c)
    rows = (await db.scalars(select(Extension).order_by(Extension.number))).all()
    up = contacts["state"] == "up"
    items = [
        ExtensionStatusOut(
            number=e.number,
            display_name=e.display_name,
            enabled=e.enabled,
            state=st.extension_state(e.enabled, by_aor.get(e.number, []), up),
            contacts=[ContactOut(**c) for c in by_aor.get(e.number, []) if e.enabled],
        )
        for e in rows
    ]
    return contacts, items


@router.get("", response_model=StatusOut, summary="Asterisk status and extension counts")
async def get_status(request: Request, db: Db, _user: Viewer) -> StatusOut:
    settings = request.app.state.settings
    info_source, _ = _sources(request)
    asterisk = await st.asterisk_status(
        request.app.state.redis, info_source, settings.status_cache_seconds
    )
    contacts, items = await _per_extension(request, db)
    enabled = await db.scalar(select(func.count()).select_from(Extension).where(Extension.enabled))
    return StatusOut(
        asterisk=AsteriskOut(**asterisk),
        extensions=ExtensionCounts(
            total=len(items),
            enabled=enabled or 0,
            online=sum(i.state == "online" for i in items) if contacts["state"] == "up" else None,
        ),
        checked_at=datetime.now(UTC),
    )


@router.get(
    "/extensions",
    response_model=ExtensionStatusList,
    summary="Registration status per extension (IP, user agent, round-trip time)",
)
async def get_extension_status(request: Request, db: Db, _user: Viewer) -> ExtensionStatusList:
    contacts, items = await _per_extension(request, db)
    return ExtensionStatusList(
        asterisk_state=contacts["state"],
        error=contacts["error"],
        items=items,
        checked_at=datetime.now(UTC),
    )


class TrunkStatusOut(BaseModel):
    name: str
    label: str
    type: str
    enabled: bool
    state: st.TrunkState
    registration: str | None
    rtt_ms: float | None


class TrunkStatusList(BaseModel):
    asterisk_state: Literal["up", "down", "unconfigured"]
    error: str | None
    items: list[TrunkStatusOut]
    checked_at: datetime


@router.get(
    "/trunks",
    response_model=TrunkStatusList,
    summary="Trunk status: registration at the provider, or reachability of an IP trunk",
)
async def get_trunk_status(request: Request, db: Db, _user: Viewer) -> TrunkStatusList:
    settings = request.app.state.settings
    redis = request.app.state.redis
    _, source = _sources(request)  # the AMI client answers both queries
    contacts = await st.contacts_status(redis, source, settings.status_cache_seconds)
    regs = await st.registrations_status(redis, source, settings.status_cache_seconds)
    by_aor: dict[str, list[dict]] = defaultdict(list)
    for c in contacts["contacts"]:
        by_aor[c["aor"]].append(c)
    up = contacts["state"] == "up" and regs["state"] == "up"
    items = []
    for t in (await db.scalars(select(Trunk).order_by(Trunk.name))).all():
        pjsip_id = TRUNK_PREFIX + t.name
        trunk_contacts = by_aor.get(pjsip_id, [])
        registration = regs["registrations"].get(pjsip_id)
        rtts = [c["rtt_ms"] for c in trunk_contacts if c["rtt_ms"] is not None]
        items.append(
            TrunkStatusOut(
                name=t.name,
                label=t.label,
                type=t.type.value,
                enabled=t.enabled,
                state=st.trunk_state(t.enabled, t.type.value, registration, trunk_contacts, up),
                registration=registration if t.enabled else None,
                rtt_ms=min(rtts) if rtts and t.enabled else None,
            )
        )
    return TrunkStatusList(
        asterisk_state=contacts["state"] if contacts["state"] != "up" else regs["state"],
        error=contacts["error"] or regs["error"],
        items=items,
        checked_at=datetime.now(UTC),
    )


class QueueMemberOut(BaseModel):
    number: str
    display_name: str | None
    state: st.MemberState
    calls_taken: int
    last_call_at: datetime | None


class QueueCallerOut(BaseModel):
    position: int
    caller_id: str | None
    wait_seconds: int


class QueueStatusOut(BaseModel):
    number: str
    name: str
    strategy: str
    waiting: int
    longest_wait_seconds: int | None
    completed: int
    abandoned: int
    avg_hold_seconds: int
    avg_talk_seconds: int
    members: list[QueueMemberOut]
    callers: list[QueueCallerOut]


class QueueStatusList(BaseModel):
    asterisk_state: Literal["up", "down", "unconfigured"]
    error: str | None
    items: list[QueueStatusOut]
    checked_at: datetime


@router.get(
    "/queues",
    response_model=QueueStatusList,
    summary="Live call queue status: callers waiting and members (counts since Asterisk start)",
)
async def get_queue_status(request: Request, db: Db, _user: Viewer) -> QueueStatusList:
    settings = request.app.state.settings
    _, source = _sources(request)  # the AMI client
    live = await st.queues_status(request.app.state.redis, source, settings.status_cache_seconds)
    up = live["state"] == "up"
    names = dict((await db.execute(select(Extension.number, Extension.display_name))).all())
    items = []
    for q in (await db.scalars(select(CallQueue).order_by(CallQueue.number))).all():
        data = live["queues"].get(f"rpbx-{q.number}", {})
        by_name = {m["name"]: m for m in data.get("members", [])}
        callers = sorted(data.get("callers", []), key=lambda c: c["position"])
        items.append(
            QueueStatusOut(
                number=q.number,
                name=q.name,
                strategy=q.strategy,
                waiting=len(callers),
                longest_wait_seconds=max((c["wait"] for c in callers), default=None),
                completed=data.get("completed", 0),
                abandoned=data.get("abandoned", 0),
                avg_hold_seconds=data.get("holdtime", 0),
                avg_talk_seconds=data.get("talktime", 0),
                members=[
                    QueueMemberOut(
                        number=m,
                        display_name=names.get(m),
                        state=st.member_state(by_name.get(m), up),
                        calls_taken=by_name.get(m, {}).get("calls_taken", 0),
                        last_call_at=(
                            datetime.fromtimestamp(by_name[m]["last_call"], UTC)
                            if by_name.get(m, {}).get("last_call")
                            else None
                        ),
                    )
                    for m in q.members
                ],
                callers=[
                    QueueCallerOut(
                        position=c["position"], caller_id=c["caller_id"], wait_seconds=c["wait"]
                    )
                    for c in callers
                ],
            )
        )
    return QueueStatusList(
        asterisk_state=live["state"], error=live["error"], items=items, checked_at=datetime.now(UTC)
    )

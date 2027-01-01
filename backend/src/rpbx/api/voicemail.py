"""Voicemail messages: list, listen, mark as heard, delete.

Messages are read from Asterisk's spool; changes go through AMI so Asterisk renumbers the folder
and updates the message waiting light. Listening and deleting are written to the audit log.
"""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import voicemail
from rpbx.asterisk.ami import AmiError
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import Extension, User

router = APIRouter(prefix="/voicemail", tags=["voicemail"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("voicemail.view"))]
Admin = Annotated[User, Depends(require("voicemail.manage"))]
Reader = Annotated[User, Depends(require("voicemail.manage", "voicemail.listen"))]
Listener = Annotated[User, Depends(require("voicemail.listen"))]
LISTEN_DEDUP_SECONDS = 600
Number = Annotated[str, PathParam(pattern=r"^\d{1,8}$")]
MessageId = Annotated[str, PathParam(pattern=r"^[0-9]{1,20}-[0-9a-f]{8}$")]


class MailboxOut(BaseModel):
    number: str
    display_name: str
    new: int
    old: int


class MessageOut(BaseModel):
    id: str
    folder: Literal["new", "old"]
    caller_number: str
    caller_name: str
    received_at: datetime
    duration_seconds: int


def _root(request: Request) -> Path:
    directory = request.app.state.settings.voicemail_dir
    if not directory:
        raise AppError(503, "voicemail.unavailable", "Voicemail storage is not configured")
    return Path(directory)


async def _mailbox(db: AsyncSession, number: str) -> Extension:
    ext = await db.scalar(select(Extension).where(Extension.number == number, Extension.voicemail))
    if ext is None:
        raise AppError(404, "voicemail.not_found", f"Extension {number} has no voicemail")
    return ext


def _find(root: Path, number: str, msg_id: str) -> voicemail.Message:
    msg = voicemail.find_message(root, number, msg_id)
    if msg is None:
        raise AppError(404, "voicemail.message_not_found", "This message does not exist")
    return msg


async def _ami(request: Request, call) -> None:
    ami = getattr(request.app.state, "ami", None)
    if ami is None:
        raise AppError(503, "voicemail.unavailable", "Asterisk cannot be reached")
    try:
        await call(ami)
    except AmiError as exc:
        raise AppError(503, "voicemail.unavailable", "Asterisk cannot be reached") from exc


@router.get("", response_model=list[MailboxOut], summary="Mailboxes with message counts")
async def list_mailboxes(request: Request, db: Db, _user: Viewer) -> list[MailboxOut]:
    root = Path(request.app.state.settings.voicemail_dir or "")
    rows = await db.scalars(select(Extension).where(Extension.voicemail).order_by(Extension.number))
    out = []
    for e in rows:
        new, old = voicemail.counts(root, e.number) if root.parts else (0, 0)
        out.append(MailboxOut(number=e.number, display_name=e.display_name, new=new, old=old))
    return out


@router.get(
    "/{number}/messages",
    response_model=list[MessageOut],
    summary="Messages of a mailbox, newest first (admin)",
)
async def list_messages(
    number: Number, request: Request, db: Db, _user: Reader
) -> list[MessageOut]:
    root = _root(request)
    await _mailbox(db, number)
    return [
        MessageOut(
            id=m.id,
            folder=m.folder,
            caller_number=m.caller_number,
            caller_name=m.caller_name,
            received_at=m.received_at,
            duration_seconds=m.duration_seconds,
        )
        for m in voicemail.list_messages(root, number)
    ]


@router.get(
    "/{number}/messages/{msg_id}/audio",
    response_class=FileResponse,
    summary="The message audio (WAV, admin, audited)",
    responses={200: {"content": {"audio/wav": {}}}},
)
async def get_audio(
    number: Number, msg_id: MessageId, request: Request, db: Db, user: Listener
) -> FileResponse:
    root = _root(request)
    await _mailbox(db, number)
    msg = _find(root, number, msg_id)
    # Every request counts, whatever part of the file it asks for; the parts of one listen
    # (the browser fetches audio in pieces) are written once per user and message in 10 minutes.
    redis = request.app.state.redis
    key = f"rpbx:vm-listen:{user.id}:{number}:{msg.id}"
    # The marker is set only after the audit row is committed, so a failed commit never hides
    # a listen (two parallel first requests may both write a row, which is harmless).
    if not await redis.exists(key):
        audit(
            db,
            "voicemail.listen",
            actor=user,
            target=number,
            ip=client_ip(request),
            details={"message": msg.id},
        )
        await db.commit()
        await redis.set(key, "1", ex=LISTEN_DEDUP_SECONDS)
    return FileResponse(
        msg.audio, media_type="audio/wav", headers={"Cache-Control": "private, no-store"}
    )


@router.post(
    "/{number}/messages/{msg_id}/heard",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Mark a new message as heard (admin)",
)
async def mark_heard(
    number: Number, msg_id: MessageId, request: Request, db: Db, _user: Reader
) -> Response:
    root = _root(request)
    await _mailbox(db, number)
    msg = _find(root, number, msg_id)
    if msg.folder == "new":
        new, old = voicemail.FOLDERS["new"], voicemail.FOLDERS["old"]
        await _ami(
            request,
            lambda ami: ami.voicemail_move(voicemail.CONTEXT, number, new, msg.id, old),
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{number}/messages/{msg_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a message (admin, audited)",
)
async def delete_message(
    number: Number, msg_id: MessageId, request: Request, db: Db, user: Admin
) -> Response:
    root = _root(request)
    await _mailbox(db, number)
    msg = _find(root, number, msg_id)
    await _ami(
        request,
        lambda ami: ami.voicemail_remove(
            voicemail.CONTEXT, number, voicemail.FOLDERS[msg.folder], msg.id
        ),
    )
    audit(
        db,
        "voicemail.delete",
        actor=user,
        target=number,
        ip=client_ip(request),
        details={"message": msg.id},
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

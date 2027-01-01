from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class CallQueue(Base):
    """A call queue (Asterisk app_queue): callers wait with music on hold until a member
    answers; after ``max_wait`` seconds, or when no member can take calls, the call goes to
    ``fallback`` (a destination, see rpbx.menus)."""

    __tablename__ = "call_queues"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(8), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # Extension numbers; the order counts for the "linear" strategy.
    members: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    strategy: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ringall")
    # Seconds a member's phone rings on each try.
    ring_time: Mapped[int] = mapped_column(Integer, nullable=False, server_default="20")
    # Seconds a caller waits at most before the fallback.
    max_wait: Mapped[int] = mapped_column(Integer, nullable=False, server_default="300")
    # Callers waiting at most at the same time (0 = no limit).
    max_callers: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Seconds after a call before a member gets the next one.
    wrapup_time: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Music on hold while waiting; off: callers hear ringing.
    music: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # Which music; None: the music of the Asterisk image.
    music_id: Mapped[int | None] = mapped_column(
        ForeignKey("music.id", ondelete="RESTRICT"), nullable=True
    )
    # Tell callers their place in the queue: off, busy (while no member is free) or always.
    announce: Mapped[str] = mapped_column(String(8), nullable=False, server_default="off")
    # Recording of the calls that come through it, as for an extension.
    recording: Mapped[str] = mapped_column(String(8), nullable=False, server_default="default")
    # Ask callers from outside for a score after the call (only while rpbx.survey is on).
    survey: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    fallback: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default='{"type": "hangup"}'
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

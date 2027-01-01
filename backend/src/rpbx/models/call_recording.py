from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class CallRecording(Base):
    """The recording of one call (see rpbx.call_recordings), also when all of it is silent because
    an extension is never recorded. It belongs to the call records by their ``linkedid``."""

    __tablename__ = "call_recordings"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Unique ids of all channels of the call: a transferred call can have records with several.
    call_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    # "ready", "incomplete" (cut off, such as by a power cut) or "silent" (nothing was recorded).
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    # Who talked when: [{"at": ms, "ms": ms, "who": [endpoint, ...]}], and where nothing was
    # recorded: [{"at": ms, "never": endpoint or "queue"}].
    parts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    # Who speaks in side-1.ogg, side-2.ogg, ...; mix.ogg has all of them.
    sides: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # For each side how loud it is, in equal pieces of the recording (rpbx.call_recordings.Peaks).
    peaks: Mapped[list[list[int]]] = mapped_column(JSONB, nullable=False)
    # Folder below the store; "" = no files.
    folder: Mapped[str] = mapped_column(String(64), nullable=False)
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Names of the files of Asterisk this was made from: a repeat after a power cut is noticed.
    sources: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_call_recordings_call_ids", "call_ids", postgresql_using="gin"),
        Index("ix_call_recordings_started_at", "started_at"),
    )

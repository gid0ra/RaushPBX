from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from rpbx.db import Base


class Music(Base):
    """Music for waiting callers: one or several tracks (see rpbx.music). Queues and calls on
    hold choose one; without a choice they play the music of the Asterisk image."""

    __tablename__ = "music"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # Id of ready-made music (rpbx.ready_music): no tracks here, and it cannot be changed.
    ready: Mapped[str | None] = mapped_column(String(32), unique=True)
    # In a mixed order instead of the order of the list.
    shuffle: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    tracks: Mapped[list["MusicTrack"]] = relationship(
        order_by="(MusicTrack.position, MusicTrack.id)",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class MusicTrack(Base):
    __tablename__ = "music_tracks"

    id: Mapped[int] = mapped_column(primary_key=True)
    music_id: Mapped[int] = mapped_column(
        ForeignKey("music.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    # File name without ending: random, never used twice.
    file: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    # Size of the converted file; the limit of the library counts these.
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class Sound(Base):
    """A prompt for voice menus. The audio lives in files named after the id (see rpbx.sounds);
    ``duration_ms`` is None until a file is uploaded or recorded."""

    __tablename__ = "sounds"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # "upload" or "phone"; None while there is no audio.
    source: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Changes with every new audio, so the browser does not play a cached old file.
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

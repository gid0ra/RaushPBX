from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class Menu(Base):
    """A voice menu (IVR): a greeting, keys to destinations, and what happens when the caller
    chooses nothing. Destinations are {"type", "target"} objects, see rpbx.menus."""

    __tablename__ = "menus"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Dialled from phones to try the menu; inbound routes point at it by this number.
    number: Mapped[str] = mapped_column(String(8), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    greeting_sound_id: Mapped[int | None] = mapped_column(
        ForeignKey("sounds.id", ondelete="RESTRICT"), nullable=True
    )
    # Played after a wrong key or no key, before the greeting is played again.
    invalid_sound_id: Mapped[int | None] = mapped_column(
        ForeignKey("sounds.id", ondelete="RESTRICT"), nullable=True
    )
    timeout: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    tries: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    direct_dial: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # [{"key": "1", "type": "extension", "target": "1001"}, ...]
    options: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    # After the last try without a valid key.
    fallback: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default='{"type": "hangup"}'
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

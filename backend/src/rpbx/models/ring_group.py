from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class RingGroup(Base):
    """A ring group: extensions that ring together (``ringall``) or one after another
    (``hunt``); if nobody answers the call goes to ``fallback`` (a destination, see
    rpbx.menus)."""

    __tablename__ = "ring_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(8), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    # Extension numbers in ring order.
    members: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    strategy: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ringall")
    # Seconds: for all members together (ringall) or for each member (hunt).
    ring_time: Mapped[int] = mapped_column(Integer, nullable=False, server_default="20")
    fallback: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default='{"type": "hangup"}'
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

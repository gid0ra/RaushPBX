from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class PanelRole(Base):
    """A role of panel users. ``admin`` and ``operator`` are always there; what they may do is in
    ``rpbx.permissions``, and their list here is empty."""

    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Never changes and is never shown: users.role names it.
    key: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    note: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    permissions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

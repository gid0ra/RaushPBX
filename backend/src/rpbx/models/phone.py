from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class Phone(Base):
    """A desk phone known by its MAC address, of a vendor whose config template RaushPBX has
    (rpbx.phones.VENDORS), optionally assigned to one extension."""

    __tablename__ = "phones"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 12 lowercase hex digits, no separators.
    mac: Mapped[str] = mapped_column(String(12), unique=True, nullable=False)
    vendor: Mapped[str] = mapped_column(String(16), nullable=False)
    model: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    # Extension number; at most one phone per extension.
    extension: Mapped[str | None] = mapped_column(String(8), unique=True, nullable=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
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
    # Cisco 79xx: the firmware load the phone should run (it fetches the files over TFTP from
    # RPBX_DATA_DIR/tftp). Empty = keep the phone's firmware.
    firmware: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    # Provisioning link /p/<token>/ (rpbx.provisioning): the token encrypted for the panel,
    # and its SHA-256 for lookup. No token = no link.
    prov_token_enc: Mapped[str | None] = mapped_column(Text)
    prov_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    prov_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prov_fetched_ip: Mapped[str | None] = mapped_column(String(45))
    # What the file fetched last had in it: a keyed fingerprint of its account settings
    # (rpbx.phone_refresh; no password can be read from it) and its extensions.
    prov_fetched_mark: Mapped[str | None] = mapped_column(String(80))
    prov_fetched_extensions: Mapped[list[str] | None] = mapped_column(JSONB)
    # Password of the phone's own web page (rpbx.web_password); empty = the default for all phones,
    # or none. web_password_fetched = the set time of the password in the file fetched last.
    web_password_enc: Mapped[str | None] = mapped_column(Text)
    web_password_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    web_password_fetched: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

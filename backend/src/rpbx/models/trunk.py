import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class TrunkType(enum.StrEnum):
    registration = "registration"  # we register at the provider with username/password
    ip = "ip"  # the provider is identified by its address; no registration


class Trunk(Base):
    __tablename__ = "trunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Short id used in the Asterisk config (section "trunk-<name>"); see rpbx.trunks.
    name: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[TrunkType] = mapped_column(
        Enum(TrunkType, name="trunk_type", native_enum=False, length=16), nullable=False
    )
    host: Mapped[str] = mapped_column(String(253), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5060")
    transport: Mapped[str] = mapped_column(String(8), nullable=False, server_default="udp")
    username: Mapped[str | None] = mapped_column(String(64))
    auth_username: Mapped[str | None] = mapped_column(String(64))
    # Fernet token (see rpbx.crypto); only returned through the audited reveal.
    secret_enc: Mapped[str | None] = mapped_column(Text)
    from_user: Mapped[str | None] = mapped_column(String(64))
    from_domain: Mapped[str | None] = mapped_column(String(253))
    codecs: Mapped[str] = mapped_column(String(64), nullable=False, server_default="alaw,ulaw")
    # Caller ID number sent on outgoing calls (unless the extension has its own); None = as is.
    caller_id: Mapped[str | None] = mapped_column(String(24))
    # Concurrent call limit for this trunk (enforced by the dialplan); None = no limit.
    max_channels: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

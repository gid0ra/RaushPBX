from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class Extension(Base):
    __tablename__ = "extensions"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(8), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    # Free text, "" = none; see rpbx.extensions.same_department for the spelling.
    department: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    # Which request of the step-by-step form made it (rpbx.api.extension_setup), so that the same
    # request sent again makes nothing twice. None = made in another way.
    setup_request: Mapped[str | None] = mapped_column(String(64), unique=True)
    # Fernet token (see rpbx.crypto); never returned by the API except via the audited reveal.
    secret_enc: Mapped[str] = mapped_column(Text, nullable=False)
    # Highest call category allowed (rpbx.routes.PERMISSIONS); international only by an admin.
    call_permission: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="national"
    )
    # Caller ID number for outside calls; None = the trunk's caller ID.
    outbound_caller_id: Mapped[str | None] = mapped_column(String(24))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # A second call while the extension is in one: "default" (the call settings), "on" or "off".
    call_waiting: Mapped[str] = mapped_column(String(8), nullable=False, server_default="default")
    # Recording of its calls: "default" (the main switch), "always", "ask" (key code) or "never".
    recording: Mapped[str] = mapped_column(String(8), nullable=False, server_default="default")
    # Voicemail box <number>@rpbx; the PIN is a Fernet token like the SIP password.
    voicemail: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    voicemail_pin_enc: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

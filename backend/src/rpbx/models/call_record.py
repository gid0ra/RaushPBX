from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class CallRecord(Base):
    """One call record (CDR), written by Asterisk (cdr_pgsql) with the insert-only role
    ``rpbx_cdr``. Asterisk matches columns by name: the standard CDR fields, plus the
    ``rpbx_*`` variables set in the dialplan with Set(CDR(rpbx_...)=...).

    A call can have more than one record: one per party pair (for example one per trunk
    tried, or after a transfer). Records of one call share ``linkedid``.
    """

    __tablename__ = "cdr"
    __table_args__ = (
        Index("ix_cdr_start", "start"),
        Index("ix_cdr_linkedid", "linkedid"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answer: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end: Mapped[datetime | None] = mapped_column("end", DateTime(timezone=True))
    clid: Mapped[str | None] = mapped_column(Text)
    src: Mapped[str | None] = mapped_column(Text)
    dst: Mapped[str | None] = mapped_column(Text)
    dcontext: Mapped[str | None] = mapped_column(Text)
    channel: Mapped[str | None] = mapped_column(Text)
    dstchannel: Mapped[str | None] = mapped_column(Text)
    lastapp: Mapped[str | None] = mapped_column(Text)
    lastdata: Mapped[str | None] = mapped_column(Text)
    # Seconds from start to end, and from answer to end (talk time).
    duration: Mapped[int | None] = mapped_column(Integer)
    billsec: Mapped[int | None] = mapped_column(Integer)
    # ANSWERED, NO ANSWER, BUSY, FAILED or CONGESTION.
    disposition: Mapped[str | None] = mapped_column(Text)
    uniqueid: Mapped[str | None] = mapped_column(Text)
    linkedid: Mapped[str | None] = mapped_column(Text)
    sequence: Mapped[int | None] = mapped_column(Integer)
    # Set by the RaushPBX dialplan.
    rpbx_direction: Mapped[str | None] = mapped_column(Text)  # internal, outbound, inbound
    rpbx_from: Mapped[str | None] = mapped_column(Text)  # caller number
    rpbx_to: Mapped[str | None] = mapped_column(Text)  # number called (as sent to the trunk)
    rpbx_extension: Mapped[str | None] = mapped_column(Text)  # the extension involved
    rpbx_trunk: Mapped[str | None] = mapped_column(Text)  # trunk id (outbound, inbound)
    # Calls RaushPBX refused itself: denied, limit, no-route, invalid; voicemail = sent to a
    # mailbox; no-answer, busy, failed = outside calls that nobody took. Empty otherwise.
    rpbx_result: Mapped[str | None] = mapped_column(Text)
    # Voice menu path: menus separated by "/", each with the keys pressed there after ":"
    # ("-" = no valid key, fallback used), e.g. "2000:1/2001:-". See [rpbx-cdr-menu].
    rpbx_ivr: Mapped[str | None] = mapped_column(Text)
    # When a person picked up an extension (seconds since 1970). Missing before v0.9.
    rpbx_picked_up: Mapped[int | None] = mapped_column(BigInteger)
    # Inbound calls through a route with office hours: open or closed. Missing before v0.9.
    rpbx_hours: Mapped[str | None] = mapped_column(Text)
    # Why an outside call failed: the provider's cause (Q.850, for example 1 = the number does
    # not exist, 34 = no free line). Missing before v0.9.
    rpbx_cause: Mapped[int | None] = mapped_column(Integer)

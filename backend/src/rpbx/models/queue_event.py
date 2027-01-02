from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class QueueEvent(Base):
    """One line of Asterisk's queue log, written by Asterisk (res_config_pgsql) with the
    insert-only role ``rpbx_cdr``. ``callid`` is the ``uniqueid`` of the caller's call record.

    ``event`` and what is in ``data1``...: ENTERQUEUE (-, caller, position), CONNECT (seconds
    waited, member's uniqueid, seconds rung), ABANDON (position, first position, seconds waited),
    EXITWITHTIMEOUT and EXITEMPTY (as ABANDON), COMPLETECALLER and COMPLETEAGENT (seconds
    waited, seconds talked, first position), RINGNOANSWER (milliseconds rung), ... RPBXREFUSED is
    written by our dialplan: the caller could not join (FULL, JOINEMPTY or JOINUNAVAIL).
    RPBXVOICEMAIL is also ours, and has no queue (NONE): a caller was in the mailbox of the
    extension in ``agent``; ``data1`` is "yes" if a message was stored, else "no". Since v0.10.
    RPBXSURVEYON and RPBXSURVEY are ours too, see rpbx.survey. Since v0.10.
    RPBXREDIRECTED too: the caller may not call the extension in ``agent`` and was sent to the one
    in ``data1`` instead, or to "voicemail" or an "announcement" (rpbx.callers). Since v0.11.
    When the database came up after Asterisk, the same values are in ``data``, separated by "|".
    """

    __tablename__ = "queue_log"
    __table_args__ = (
        Index("ix_queue_log_time", "time"),
        Index("ix_queue_log_callid", "callid"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    callid: Mapped[str | None] = mapped_column(Text)
    queuename: Mapped[str | None] = mapped_column(Text)  # rpbx-<number>
    agent: Mapped[str | None] = mapped_column(Text)  # extension of the member
    event: Mapped[str | None] = mapped_column(Text)
    data: Mapped[str | None] = mapped_column(Text)
    data1: Mapped[str | None] = mapped_column(Text)
    data2: Mapped[str | None] = mapped_column(Text)
    data3: Mapped[str | None] = mapped_column(Text)
    data4: Mapped[str | None] = mapped_column(Text)
    data5: Mapped[str | None] = mapped_column(Text)

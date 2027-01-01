from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from rpbx.db import Base


class SurveyFollowUp(Base):
    """A low score of the survey that somebody has taken care of. No row: still open. It goes when
    its event in the queue log is deleted (``call_records.delete_old``)."""

    __tablename__ = "survey_follow_ups"

    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    done_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    done_by: Mapped[str] = mapped_column(Text)  # the name, also when the user is deleted later

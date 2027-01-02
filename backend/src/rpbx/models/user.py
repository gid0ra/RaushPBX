import enum
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from rpbx.db import Base
from rpbx.models.role import PanelRole
from rpbx.permissions import of_role


class Role(enum.StrEnum):
    """The roles that are always there; an admin can make more (``PanelRole``)."""

    admin = "admin"
    operator = "operator"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        String(16), ForeignKey("roles.key", ondelete="RESTRICT"), nullable=False, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # Somebody else knows it: at the next sign-in the user chooses their own.
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Read together with the user on every request, so a change of the role counts at once.
    role_row: Mapped[PanelRole] = relationship(lazy="joined", innerjoin=True, viewonly=True)

    @property
    def permissions(self) -> list[str]:
        return sorted(of_role(self.role, self.role_row.permissions))

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from rpbx.db import Base
from rpbx.models.trunk import Trunk


class OutboundRoute(Base):
    """Calls to outside numbers: dial patterns and an ordered list of trunks (see rpbx.routes)."""

    __tablename__ = "outbound_routes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    # Lower runs first: the first route whose pattern matches the dialed number is used.
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    # [{"prefix": "9", "match": "X.", "prepend": ""}, ...]
    patterns: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    trunks: Mapped[list["OutboundRouteTrunk"]] = relationship(
        order_by="OutboundRouteTrunk.position",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class OutboundRouteTrunk(Base):
    """Trunks of a route, tried in ``position`` order (failover)."""

    __tablename__ = "outbound_route_trunks"

    route_id: Mapped[int] = mapped_column(
        ForeignKey("outbound_routes.id", ondelete="CASCADE"), primary_key=True
    )
    trunk_id: Mapped[int] = mapped_column(
        ForeignKey("trunks.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    trunk: Mapped[Trunk] = relationship(lazy="selectin")

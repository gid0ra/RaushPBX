"""outbound routes, caller IDs

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("trunks", sa.Column("caller_id", sa.String(length=24), nullable=True))
    op.add_column(
        "extensions", sa.Column("outbound_caller_id", sa.String(length=24), nullable=True)
    )
    op.create_table(
        "outbound_routes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("position", sa.Integer(), server_default="100", nullable=False),
        sa.Column("patterns", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outbound_routes")),
        sa.UniqueConstraint("name", name=op.f("uq_outbound_routes_name")),
    )
    op.create_table(
        "outbound_route_trunks",
        sa.Column("route_id", sa.Integer(), nullable=False),
        sa.Column("trunk_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["route_id"],
            ["outbound_routes.id"],
            name=op.f("fk_outbound_route_trunks_route_id_outbound_routes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["trunk_id"],
            ["trunks.id"],
            name=op.f("fk_outbound_route_trunks_trunk_id_trunks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("route_id", "trunk_id", name=op.f("pk_outbound_route_trunks")),
    )


def downgrade() -> None:
    op.drop_table("outbound_route_trunks")
    op.drop_table("outbound_routes")
    op.drop_column("extensions", "outbound_caller_id")
    op.drop_column("trunks", "caller_id")

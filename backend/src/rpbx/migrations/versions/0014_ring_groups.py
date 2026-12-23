"""ring groups

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ring_groups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(length=8), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column(
            "members", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("strategy", sa.String(length=16), server_default="ringall", nullable=False),
        sa.Column("ring_time", sa.Integer(), server_default="20", nullable=False),
        sa.Column(
            "fallback",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default='{"type": "hangup"}',
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ring_groups")),
        sa.UniqueConstraint("number", name=op.f("uq_ring_groups_number")),
    )


def downgrade() -> None:
    # Destinations that point at a ring group would be left dangling: they hang up instead.
    op.execute(
        'UPDATE inbound_routes SET destination = \'{"type": "hangup"}\'::jsonb '
        "WHERE destination->>'type' = 'group'"
    )
    op.execute(
        'UPDATE inbound_routes SET closed_destination = \'{"type": "hangup"}\'::jsonb '
        "WHERE closed_destination->>'type' = 'group'"
    )
    op.execute(
        'UPDATE menus SET fallback = \'{"type": "hangup"}\'::jsonb '
        "WHERE fallback->>'type' = 'group'"
    )
    op.execute(
        "UPDATE menus SET options = (SELECT coalesce(jsonb_agg(o ORDER BY i), '[]'::jsonb) "
        "FROM jsonb_array_elements(options) WITH ORDINALITY AS t(o, i) "
        "WHERE o->>'type' <> 'group')"
    )
    op.execute(
        'UPDATE app_settings SET value = \'{"type": "hangup"}\'::jsonb '
        "WHERE key = 'calls.inbound_default' AND value->>'type' = 'group'"
    )
    op.drop_table("ring_groups")

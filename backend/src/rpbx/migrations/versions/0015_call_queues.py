"""call queues

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "call_queues",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(length=8), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column(
            "members", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("strategy", sa.String(length=16), server_default="ringall", nullable=False),
        sa.Column("ring_time", sa.Integer(), server_default="20", nullable=False),
        sa.Column("max_wait", sa.Integer(), server_default="300", nullable=False),
        sa.Column("max_callers", sa.Integer(), server_default="0", nullable=False),
        sa.Column("wrapup_time", sa.Integer(), server_default="0", nullable=False),
        sa.Column("music", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("announce_position", sa.Boolean(), server_default="false", nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_call_queues")),
        sa.UniqueConstraint("number", name=op.f("uq_call_queues_number")),
    )


def downgrade() -> None:
    # Destinations that point at a queue would be left dangling: they hang up instead.
    op.execute(
        'UPDATE inbound_routes SET destination = \'{"type": "hangup"}\'::jsonb '
        "WHERE destination->>'type' = 'queue'"
    )
    op.execute(
        'UPDATE inbound_routes SET closed_destination = \'{"type": "hangup"}\'::jsonb '
        "WHERE closed_destination->>'type' = 'queue'"
    )
    op.execute(
        'UPDATE menus SET fallback = \'{"type": "hangup"}\'::jsonb '
        "WHERE fallback->>'type' = 'queue'"
    )
    op.execute(
        'UPDATE ring_groups SET fallback = \'{"type": "hangup"}\'::jsonb '
        "WHERE fallback->>'type' = 'queue'"
    )
    op.execute(
        "UPDATE menus SET options = (SELECT coalesce(jsonb_agg(o ORDER BY i), '[]'::jsonb) "
        "FROM jsonb_array_elements(options) WITH ORDINALITY AS t(o, i) "
        "WHERE o->>'type' <> 'queue')"
    )
    op.execute(
        'UPDATE app_settings SET value = \'{"type": "hangup"}\'::jsonb '
        "WHERE key = 'calls.inbound_default' AND value->>'type' = 'queue'"
    )
    op.drop_table("call_queues")

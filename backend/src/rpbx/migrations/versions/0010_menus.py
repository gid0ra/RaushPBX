"""voice menus (IVR)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "menus",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(length=8), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("greeting_sound_id", sa.Integer(), nullable=True),
        sa.Column("invalid_sound_id", sa.Integer(), nullable=True),
        sa.Column("timeout", sa.Integer(), server_default="5", nullable=False),
        sa.Column("tries", sa.Integer(), server_default="3", nullable=False),
        sa.Column("direct_dial", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "options", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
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
        sa.ForeignKeyConstraint(
            ["greeting_sound_id"],
            ["sounds.id"],
            name=op.f("fk_menus_greeting_sound_id_sounds"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invalid_sound_id"],
            ["sounds.id"],
            name=op.f("fk_menus_invalid_sound_id_sounds"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_menus")),
        sa.UniqueConstraint("number", name=op.f("uq_menus_number")),
    )


def downgrade() -> None:
    op.drop_table("menus")

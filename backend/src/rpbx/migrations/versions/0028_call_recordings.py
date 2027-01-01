"""recordings of calls

Revision ID: 0028
Revises: 0027
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "call_recordings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("call_ids", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("parts", postgresql.JSONB(), nullable=False),
        sa.Column("sides", postgresql.JSONB(), nullable=False),
        sa.Column("peaks", postgresql.JSONB(), nullable=False),
        sa.Column("folder", sa.String(64), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column("sources", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_call_recordings_call_ids", "call_recordings", ["call_ids"], postgresql_using="gin"
    )
    op.create_index("ix_call_recordings_started_at", "call_recordings", ["started_at"])


def downgrade() -> None:
    op.drop_table("call_recordings")

"""extensions: call waiting (system default, on or off)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "extensions",
        sa.Column("call_waiting", sa.String(8), server_default="default", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("extensions", "call_waiting")

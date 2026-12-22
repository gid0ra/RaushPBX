"""call permission per extension

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "extensions",
        sa.Column(
            "call_permission", sa.String(length=16), server_default="national", nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("extensions", "call_permission")

"""phone firmware load (Cisco 79xx over TFTP)

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "phones",
        sa.Column("firmware", sa.String(length=64), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("phones", "firmware")

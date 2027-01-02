"""who may call an extension

Revision ID: 0037
Revises: 0035
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0037"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Empty = everybody, as before.
    op.add_column("extensions", sa.Column("callers", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("extensions", "callers")

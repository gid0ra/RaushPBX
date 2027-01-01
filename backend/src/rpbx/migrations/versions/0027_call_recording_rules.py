"""recording of calls: a rule for each extension and each queue

Revision ID: 0027
Revises: 0026
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("extensions", "call_queues")


def upgrade() -> None:
    # "default" follows the main switch, which is off until an admin switches it on.
    for table in TABLES:
        op.add_column(
            table, sa.Column("recording", sa.String(8), server_default="default", nullable=False)
        )


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "recording")

"""call queues: announce the position off, always or only when all members are busy

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "call_queues", sa.Column("announce", sa.String(8), server_default="off", nullable=False)
    )
    # On always meant: only while no member is free. Every queue keeps what it does.
    op.execute("UPDATE call_queues SET announce = 'busy' WHERE announce_position")
    op.drop_column("call_queues", "announce_position")


def downgrade() -> None:
    op.add_column(
        "call_queues",
        sa.Column("announce_position", sa.Boolean(), server_default="false", nullable=False),
    )
    op.execute("UPDATE call_queues SET announce_position = announce <> 'off'")
    op.drop_column("call_queues", "announce")

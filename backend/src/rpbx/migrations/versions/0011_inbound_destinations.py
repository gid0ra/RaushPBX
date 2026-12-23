"""inbound routes go to a destination (extension, voice menu, hang up)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "inbound_routes",
        sa.Column("destination", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    # Existing routes keep ringing their extension.
    op.execute(
        "UPDATE inbound_routes SET destination = "
        "jsonb_build_object('type', 'extension', 'target', extension)"
    )
    op.alter_column("inbound_routes", "destination", nullable=False)
    op.drop_column("inbound_routes", "extension")


def downgrade() -> None:
    op.add_column("inbound_routes", sa.Column("extension", sa.String(length=8), nullable=True))
    # Routes to a menu or to hang up have no extension: they are removed.
    op.execute("DELETE FROM inbound_routes WHERE destination->>'type' <> 'extension'")
    op.execute("UPDATE inbound_routes SET extension = destination->>'target'")
    op.alter_column("inbound_routes", "extension", nullable=False)
    op.drop_column("inbound_routes", "destination")

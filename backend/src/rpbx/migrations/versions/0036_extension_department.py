"""department of an extension, and the request that made it

Revision ID: 0036
Revises: 0035
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "extensions",
        sa.Column("department", sa.String(length=64), server_default="", nullable=False),
    )
    op.add_column("extensions", sa.Column("setup_request", sa.String(length=64), nullable=True))
    op.create_unique_constraint(
        op.f("uq_extensions_setup_request"), "extensions", ["setup_request"]
    )


def downgrade() -> None:
    op.drop_constraint(op.f("uq_extensions_setup_request"), "extensions", type_="unique")
    op.drop_column("extensions", "setup_request")
    op.drop_column("extensions", "department")

"""password of a desk phone's web page

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("phones", sa.Column("web_password_enc", sa.Text(), nullable=True))
    for name in ("web_password_set_at", "web_password_fetched"):
        op.add_column("phones", sa.Column(name, sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("phones", "web_password_fetched")
    op.drop_column("phones", "web_password_set_at")
    op.drop_column("phones", "web_password_enc")

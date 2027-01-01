"""what a desk phone fetched last: fingerprint of its settings and its extensions

Revision ID: 0030
Revises: 0028
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0030"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Phones that fetched before this version get theirs when the API starts
    # (rpbx.phone_refresh.remember_known).
    op.add_column("phones", sa.Column("prov_fetched_mark", sa.String(80), nullable=True))
    op.add_column("phones", sa.Column("prov_fetched_extensions", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("phones", "prov_fetched_extensions")
    op.drop_column("phones", "prov_fetched_mark")

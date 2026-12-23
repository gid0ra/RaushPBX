"""voice menu path in call records

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # rpbx_cdr has INSERT on the whole table, so it may write the new column too. Asterisk
    # reads the columns when cdr_pgsql connects: the API reloads it at start.
    op.add_column("cdr", sa.Column("rpbx_ivr", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("cdr", "rpbx_ivr")

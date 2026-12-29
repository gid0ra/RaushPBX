"""call records: open or closed hours, and why an outside call failed

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Set in the dialplan. Asterisk sees the columns when the API loads cdr_pgsql again at start.
    op.add_column("cdr", sa.Column("rpbx_hours", sa.Text()))
    op.add_column("cdr", sa.Column("rpbx_cause", sa.Integer()))


def downgrade() -> None:
    op.drop_column("cdr", "rpbx_cause")
    op.drop_column("cdr", "rpbx_hours")

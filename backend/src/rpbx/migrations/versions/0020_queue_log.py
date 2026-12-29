"""queue events written by Asterisk, and when a person picked up a call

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

# The names are those of Asterisk's queue log; it finds the columns by name. It looks at the table
# once, at its start: when the database is not there yet, it writes all parameters into "data"
# (separated by "|") instead of data1 to data5.
TEXT_COLUMNS = (
    "callid",
    "queuename",
    "agent",
    "event",
    "data",
    "data1",
    "data2",
    "data3",
    "data4",
    "data5",
)


def upgrade() -> None:
    # Seconds since 1970, set by [rpbx-picked-up] in the dialplan.
    op.add_column("cdr", sa.Column("rpbx_picked_up", sa.BigInteger()))
    op.create_table(
        "queue_log",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("time", sa.DateTime(timezone=True)),
        *(sa.Column(name, sa.Text()) for name in TEXT_COLUMNS),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_queue_log_time", "queue_log", ["time"])
    op.create_index("ix_queue_log_callid", "queue_log", ["callid"])
    # The role of the call records (0008): it may add, not read or change.
    op.execute("GRANT INSERT ON queue_log TO rpbx_cdr")
    op.execute("GRANT USAGE ON SEQUENCE queue_log_id_seq TO rpbx_cdr")


def downgrade() -> None:
    op.drop_table("queue_log")
    op.drop_column("cdr", "rpbx_picked_up")

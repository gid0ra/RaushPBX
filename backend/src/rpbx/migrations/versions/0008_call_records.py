"""call records (CDR) written by Asterisk with an insert-only role

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TEXT_COLUMNS = (
    "clid",
    "src",
    "dst",
    "dcontext",
    "channel",
    "dstchannel",
    "lastapp",
    "lastdata",
    "disposition",
    "uniqueid",
    "linkedid",
    "rpbx_direction",
    "rpbx_from",
    "rpbx_to",
    "rpbx_extension",
    "rpbx_trunk",
    "rpbx_result",
)


def upgrade() -> None:
    op.create_table(
        "cdr",
        # bigserial (a column default), not an identity column: cdr_pgsql skips only columns
        # that have a default when it has no value for them.
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("start", sa.DateTime(timezone=True)),
        sa.Column("answer", sa.DateTime(timezone=True)),
        sa.Column("end", sa.DateTime(timezone=True)),
        sa.Column("duration", sa.Integer()),
        sa.Column("billsec", sa.Integer()),
        sa.Column("sequence", sa.Integer()),
        *(sa.Column(name, sa.Text()) for name in TEXT_COLUMNS),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_cdr_start", "cdr", ["start"])
    op.create_index("ix_cdr_linkedid", "cdr", ["linkedid"])
    # Asterisk logs in as rpbx_cdr and may only add records. The password (and LOGIN) is set
    # by the API at start-up from RPBX_CDR_DB_PASSWORD (rpbx.cdr.ensure_writer).
    op.execute(
        "DO $$ BEGIN "
        "IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'rpbx_cdr') THEN "
        "CREATE ROLE rpbx_cdr NOLOGIN NOINHERIT; END IF; END $$"
    )
    op.execute("GRANT INSERT ON cdr TO rpbx_cdr")
    op.execute("GRANT USAGE ON SEQUENCE cdr_id_seq TO rpbx_cdr")
    # Asterisk writes local times without a zone; it is configured for UTC (cdr_pgsql.conf).
    op.execute("ALTER ROLE rpbx_cdr SET timezone = 'UTC'")


def downgrade() -> None:
    op.drop_table("cdr")
    op.execute("DROP ROLE IF EXISTS rpbx_cdr")

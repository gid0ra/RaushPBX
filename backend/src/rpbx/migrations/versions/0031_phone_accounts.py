"""several extensions on one desk phone: a table of accounts

Revision ID: 0031
Revises: 0030
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Every phone's extension becomes its account 1. phones.extension stays and is kept the same as
    # account 1, so the version before this one still finds it.
    op.create_table(
        "phone_accounts",
        sa.Column(
            "phone_id",
            sa.Integer(),
            sa.ForeignKey("phones.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("position", sa.SmallInteger(), primary_key=True, autoincrement=False),
        sa.Column("extension", sa.String(8), nullable=False),
        sa.UniqueConstraint(
            "extension",
            name="uq_phone_accounts_extension",
            deferrable=True,
            initially="DEFERRED",
        ),
        sa.CheckConstraint("position >= 1", name="ck_phone_accounts_position"),
    )
    op.execute(
        "INSERT INTO phone_accounts (phone_id, position, extension) "
        "SELECT id, 1, extension FROM phones WHERE extension IS NOT NULL"
    )
    op.add_column("phones", sa.Column("prov_given_accounts", JSONB(), nullable=True))
    # A phone that has fetched a file had account 1 in it, and no other.
    op.execute(
        "UPDATE phones SET prov_given_accounts = '[1]' "
        "WHERE prov_fetched_at IS NOT NULL OR prov_fetched_mark IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("phones", "prov_given_accounts")
    op.drop_table("phone_accounts")

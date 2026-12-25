"""phone provisioning links

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("phones", sa.Column("prov_token_enc", sa.Text(), nullable=True))
    op.add_column("phones", sa.Column("prov_token_hash", sa.String(length=64), nullable=True))
    op.add_column("phones", sa.Column("prov_fetched_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("phones", sa.Column("prov_fetched_ip", sa.String(length=45), nullable=True))
    op.create_unique_constraint(op.f("uq_phones_prov_token_hash"), "phones", ["prov_token_hash"])


def downgrade() -> None:
    op.drop_constraint(op.f("uq_phones_prov_token_hash"), "phones", type_="unique")
    for column in ("prov_fetched_ip", "prov_fetched_at", "prov_token_hash", "prov_token_enc"):
        op.drop_column("phones", column)

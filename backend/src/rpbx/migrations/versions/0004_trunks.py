"""trunks

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

trunk_type = sa.Enum("registration", "ip", name="trunk_type", native_enum=False, length=16)


def upgrade() -> None:
    op.create_table(
        "trunks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("type", trunk_type, nullable=False),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("port", sa.Integer(), server_default="5060", nullable=False),
        sa.Column("transport", sa.String(length=8), server_default="udp", nullable=False),
        sa.Column("username", sa.String(length=64), nullable=True),
        sa.Column("auth_username", sa.String(length=64), nullable=True),
        sa.Column("secret_enc", sa.Text(), nullable=True),
        sa.Column("from_user", sa.String(length=64), nullable=True),
        sa.Column("from_domain", sa.String(length=253), nullable=True),
        sa.Column("codecs", sa.String(length=64), server_default="alaw,ulaw", nullable=False),
        sa.Column("max_channels", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trunks")),
        sa.UniqueConstraint("name", name=op.f("uq_trunks_name")),
    )


def downgrade() -> None:
    op.drop_table("trunks")

"""roles that an admin makes

Revision ID: 0034
Revises: 0033
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # users.role stays as it is and names a row here, so the version before this one still reads
    # every user with one of the two first roles.
    op.create_table(
        "roles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(16), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("note", sa.String(200), server_default="", nullable=False),
        sa.Column("permissions", JSONB(), server_default="[]", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("key", name=op.f("uq_roles_key")),
        sa.UniqueConstraint("name", name=op.f("uq_roles_name")),
    )
    op.execute("INSERT INTO roles (key, name) VALUES ('admin', 'admin'), ('operator', 'operator')")
    op.create_foreign_key(
        op.f("fk_users_role_roles"), "users", "roles", ["role"], ["key"], ondelete="RESTRICT"
    )
    op.create_index(op.f("ix_users_role"), "users", ["role"])


def downgrade() -> None:
    op.drop_index(op.f("ix_users_role"), "users")
    op.drop_constraint(op.f("fk_users_role_roles"), "users", type_="foreignkey")
    # The version before knows two roles; nobody gets more than they had.
    op.execute("UPDATE users SET role = 'operator' WHERE role NOT IN ('admin', 'operator')")
    op.drop_table("roles")

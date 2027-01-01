"""hold music: the ready-made music

Revision ID: 0026
Revises: 0025
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("music", sa.Column("ready", sa.String(32), nullable=True, unique=True))
    # Only offered: nothing that is played now changes (rpbx.ready_music).
    op.execute(
        "INSERT INTO music (name, ready) VALUES"
        " ('Handpan', 'handpan'), ('Saxophone', 'sax'), ('Harmonica', 'harmonica')"
    )


def downgrade() -> None:
    op.execute("UPDATE call_queues SET music_id = NULL WHERE music_id IN"
               " (SELECT id FROM music WHERE ready IS NOT NULL)")  # fmt: skip
    op.execute("DELETE FROM music WHERE ready IS NOT NULL")
    op.drop_column("music", "ready")

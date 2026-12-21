"""Run Alembic migrations programmatically (API start-up and `python -m rpbx.db.migrate`)."""

import logging
import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.exc import DBAPIError

from rpbx.config import get_settings

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def alembic_config(database_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    # ConfigParser interpolation: a literal % must be doubled.
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def upgrade(database_url: str, revision: str = "head", wait_seconds: int = 60) -> None:
    """Upgrade the schema, retrying while the database is still starting."""
    cfg = alembic_config(database_url)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            command.upgrade(cfg, revision)
            log.info("database schema is at %s", revision)
            return
        except (OSError, DBAPIError) as exc:
            if time.monotonic() > deadline:
                raise
            log.warning("database not reachable yet (%s), retrying", exc)
            time.sleep(2)


def downgrade(database_url: str, revision: str) -> None:
    command.downgrade(alembic_config(database_url), revision)


def main(argv: list[str]) -> int:
    url = get_settings().database_url
    cmd = argv[1] if len(argv) > 1 else "upgrade"
    if cmd == "upgrade":
        upgrade(url, argv[2] if len(argv) > 2 else "head")
    elif cmd == "downgrade" and len(argv) > 2:
        downgrade(url, argv[2])
    elif cmd == "current":
        command.current(alembic_config(url), verbose=True)
    else:
        print("usage: python -m rpbx.db.migrate [upgrade [rev] | downgrade <rev> | current]")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

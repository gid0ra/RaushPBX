"""Entry point: ``rpbx-api`` / ``python -m rpbx``."""

import asyncio

import uvicorn

from rpbx.backup import recover
from rpbx.cdr import ensure_writer
from rpbx.config import get_settings
from rpbx.db.migrate import upgrade
from rpbx.log import configure_logging


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.migrate_on_start:
        upgrade(settings.database_url)
        asyncio.run(recover(settings))  # a restore that a power cut interrupted
        ensure_writer(settings.database_url, settings.cdr_db_password)
    uvicorn.run(
        "rpbx.main:create_app",
        factory=True,
        host=settings.api_host,
        port=settings.api_port,
        log_level=settings.log_level,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()

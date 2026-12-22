"""Call records (CDR): the database role Asterisk writes with."""

import asyncio
import logging
import re
from typing import Protocol

from sqlalchemy import text

from rpbx.asterisk.ari import AriError
from rpbx.db import make_engine

log = logging.getLogger(__name__)

WRITER_ROLE = "rpbx_cdr"
CDR_MODULE = "cdr_pgsql.so"
# deploy/gen-secrets.sh makes 32 letters and digits; anything else is refused, so the
# password can be written into the statement (ALTER ROLE takes no bind parameters).
_PASSWORD_RE = re.compile(r"^[A-Za-z0-9]{16,128}$")


async def _ensure_writer(database_url: str, password: str) -> None:
    engine = make_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"ALTER ROLE {WRITER_ROLE} WITH LOGIN PASSWORD '{password}'"))
    finally:
        await engine.dispose()


def ensure_writer(database_url: str, password: str) -> None:
    """Let Asterisk log in as rpbx_cdr with the password from .env (run after migrations)."""
    if not password:
        log.warning("RPBX_CDR_DB_PASSWORD is not set: Asterisk cannot write call records")
        return
    if not _PASSWORD_RE.match(password):
        raise ValueError("RPBX_CDR_DB_PASSWORD must be 16-128 letters and digits")
    asyncio.run(_ensure_writer(database_url, password))
    log.info("call record writer role is ready")


class ModuleRestarter(Protocol):
    async def restart_module(self, module: str) -> None: ...


async def refresh_asterisk_writer(
    ari: ModuleRestarter, attempts: int = 60, delay: float = 5.0
) -> bool:
    """Make Asterisk's cdr_pgsql connect again and read the table's columns.

    cdr_pgsql reads the columns only when it connects at load time. If Asterisk started
    before rpbx_cdr could log in (first start, or the database was late), it drops every
    record until the module is loaded again. Run once at API start, after ensure_writer;
    retries while Asterisk is not reachable yet.
    """
    for attempt in range(1, attempts + 1):
        try:
            await ari.restart_module(CDR_MODULE)
        except AriError as exc:
            if attempt == attempts:
                log.warning("call records: could not reload %s: %s", CDR_MODULE, exc)
                return False
            await asyncio.sleep(delay)
            continue
        log.info("call records: %s reloaded in Asterisk", CDR_MODULE)
        return True
    return False

"""Call records (CDR): the database role Asterisk writes with."""

import asyncio
import base64
import hashlib
import hmac
import logging
import os
import re
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from rpbx.asterisk.ari import AriError
from rpbx.db import make_engine

log = logging.getLogger(__name__)

WRITER_ROLE = "rpbx_cdr"
CDR_MODULE = "cdr_pgsql.so"
# deploy/gen-secrets.sh makes 32 letters and digits; anything else is refused (and such a
# password needs no SASLprep normalisation for SCRAM).
_PASSWORD_RE = re.compile(r"^[A-Za-z0-9]{16,128}\Z")
SCRAM_ITERATIONS = 4096


def scram_verifier(password: str, salt: bytes | None = None) -> str:
    """The SCRAM-SHA-256 verifier PostgreSQL stores for a password (RFC 5802/7677). Sending
    it instead of the password keeps the password out of the statement, the server log and
    any error message."""
    salt = salt if salt is not None else os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, SCRAM_ITERATIONS)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()

    def b64(data: bytes) -> str:
        return base64.b64encode(data).decode()

    return f"SCRAM-SHA-256${SCRAM_ITERATIONS}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


async def _ensure_writer(database_url: str, password: str) -> None:
    # ALTER ROLE takes no bind parameters; the verifier holds only base64, $ and :. Sent
    # unchanged with exec_driver_sql (text() would read ":xyz" in it as a bind parameter).
    statement = f"ALTER ROLE {WRITER_ROLE} WITH LOGIN PASSWORD '{scram_verifier(password)}'"
    engine = make_engine(database_url)
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql(statement)
    except SQLAlchemyError as exc:
        # The exception text would repeat the statement: report the error class only.
        orig = getattr(exc, "orig", None)
        reason = type(orig).__name__ if orig is not None else type(exc).__name__
        raise RuntimeError(f"cannot set the password of role {WRITER_ROLE}: {reason}") from None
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

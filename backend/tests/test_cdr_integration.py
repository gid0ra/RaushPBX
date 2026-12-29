"""Call records table and the insert-only role Asterisk writes with (real PostgreSQL)."""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from rpbx.cdr import ensure_writer
from rpbx.db import make_engine

from .conftest import TEST_DATABASE_URL
from .test_trunks_integration import _clean, _schema  # noqa: F401

pytestmark = pytest.mark.integration

WRITER_PW = "cdrWriterTestPassword123"


async def _as_writer(statement: str) -> None:
    url = make_url(TEST_DATABASE_URL).set(username="rpbx_cdr", password=WRITER_PW)
    engine = make_engine(url.render_as_string(hide_password=False))
    try:
        async with engine.begin() as conn:
            await conn.execute(text(statement))
    finally:
        await engine.dispose()


def test_writer_can_insert_but_not_read_or_change():
    ensure_writer(TEST_DATABASE_URL, WRITER_PW)
    asyncio.run(
        _as_writer(
            'INSERT INTO cdr (start, answer, "end", duration, billsec, disposition, '
            "rpbx_direction, rpbx_from, rpbx_to, rpbx_extension, rpbx_trunk) VALUES "
            "('2026-12-22 10:00:00', '2026-12-22 10:00:05', '2026-12-22 10:01:05', 65, 60, "
            "'ANSWERED', 'outbound', '1001', '09121234567', '1001', 'trunk-prov1')"
        )
    )
    for statement in ("SELECT count(*) FROM cdr", "DELETE FROM cdr", "UPDATE cdr SET src = 'x'"):
        with pytest.raises(DBAPIError):
            asyncio.run(_as_writer(statement))


def test_writer_can_only_add_queue_events():
    ensure_writer(TEST_DATABASE_URL, WRITER_PW)
    # As res_config_pgsql does it: every value is a text.
    asyncio.run(
        _as_writer(
            "INSERT INTO queue_log (time, callid, queuename, agent, event, data1, data2, data3, "
            "data4, data5) VALUES ('2026-12-22 10:00:00.123456', '1.2', 'rpbx-2200', '1006', "
            "'CONNECT', '4', '1.3', '4', '', '')"
        )
    )
    for statement in ("SELECT count(*) FROM queue_log", "DELETE FROM queue_log"):
        with pytest.raises(DBAPIError):
            asyncio.run(_as_writer(statement))


def test_writer_times_are_utc():
    ensure_writer(TEST_DATABASE_URL, WRITER_PW)
    asyncio.run(
        _as_writer("INSERT INTO cdr (start, rpbx_to) VALUES ('2026-12-22 10:00:00', 'utc-test')")
    )

    async def read() -> str:
        engine = make_engine(TEST_DATABASE_URL)
        async with engine.connect() as conn:
            value = await conn.scalar(
                text("SELECT start AT TIME ZONE 'UTC' FROM cdr WHERE rpbx_to = 'utc-test'")
            )
        await engine.dispose()
        return value.isoformat()

    assert asyncio.run(read()) == "2026-12-22T10:00:00"

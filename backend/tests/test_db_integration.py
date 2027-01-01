"""Integration tests against a real PostgreSQL and Redis (CI service containers)."""

import asyncio

import pytest
from sqlalchemy import text

from rpbx.db import make_engine
from rpbx.db.migrate import downgrade, upgrade

from .conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.integration


async def _tables() -> set[str]:
    engine = make_engine(TEST_DATABASE_URL)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            return {r[0] for r in rows}
    finally:
        await engine.dispose()


def test_migrations_upgrade_downgrade_roundtrip():
    upgrade(TEST_DATABASE_URL)
    assert {"app_settings", "alembic_version"} <= asyncio.run(_tables())
    downgrade(TEST_DATABASE_URL, "base")
    assert "app_settings" not in asyncio.run(_tables())
    upgrade(TEST_DATABASE_URL)
    assert "app_settings" in asyncio.run(_tables())


def test_phones_of_before_get_account_1():
    """Migration 0031: a phone's extension becomes its account 1."""

    async def run(*statements):
        engine = make_engine(TEST_DATABASE_URL)
        try:
            async with engine.begin() as conn:
                return [await conn.execute(text(s)) for s in statements]
        finally:
            await engine.dispose()

    upgrade(TEST_DATABASE_URL)
    downgrade(TEST_DATABASE_URL, "0030")
    asyncio.run(
        run(
            "DELETE FROM phones",
            "INSERT INTO phones (mac, vendor, extension, prov_fetched_at) VALUES "
            "('001ebe000001', 'cisco-79xx', '1001', now()), "
            "('c074ad000001', 'grandstream', '1002', NULL), ('c074ad000002', 'yealink', NULL, NULL)",
        )
    )
    upgrade(TEST_DATABASE_URL)
    rows = asyncio.run(
        run(
            "SELECT mac, p.extension, position, a.extension, prov_given_accounts FROM phones p "
            "LEFT JOIN phone_accounts a ON a.phone_id = p.id ORDER BY mac"
        )
    )[0].all()
    assert [tuple(r) for r in rows] == [
        ("001ebe000001", "1001", 1, "1001", [1]),
        ("c074ad000001", "1002", 1, "1002", None),
        ("c074ad000002", None, None, None, None),
    ]
    asyncio.run(run("DELETE FROM phones"))


def test_health_ok_with_real_services(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200, resp.text
    assert resp.json()["checks"] == {"db": "ok", "redis": "ok"}

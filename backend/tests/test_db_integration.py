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


def test_health_ok_with_real_services(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200, resp.text
    assert resp.json()["checks"] == {"db": "ok", "redis": "ok"}

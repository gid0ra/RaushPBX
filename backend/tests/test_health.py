import pytest
from fastapi.testclient import TestClient

from rpbx import __version__
from rpbx.config import Settings
from rpbx.main import create_app


async def ok(_request):
    return None


async def boom(_request):
    raise ConnectionError("down")


def test_health_ok_when_all_checks_pass(app, client):
    app.state.health_checks = {"db": ok, "redis": ok}
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "version": __version__,
        "checks": {"db": "ok", "redis": "ok"},
    }


@pytest.mark.parametrize(("db", "redis", "expected"), [(boom, ok, "db"), (ok, boom, "redis")])
def test_health_degraded_when_a_dependency_fails(app, client, db, redis, expected):
    app.state.health_checks = {"db": db, "redis": redis}
    resp = client.get("/api/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["checks"][expected] == "error"


def test_health_reports_error_for_unreachable_services():
    # Real checks against closed ports, independent of any test services.
    settings = Settings(
        environment="test",
        log_level="warning",
        database_url="postgresql+asyncpg://rpbx@127.0.0.1:1/none",
        redis_url="redis://127.0.0.1:1/0",
        secret_key="test-secret-key-0123456789abcdefghijklmnop",
    )
    with TestClient(create_app(settings)) as client:
        resp = client.get("/api/health")
    assert resp.status_code == 503
    assert resp.json()["checks"] == {"db": "error", "redis": "error"}


def test_openapi_served_under_api_prefix(client):
    assert client.get("/api/openapi.json").status_code == 200
    assert client.get("/api/docs").status_code == 200
    assert client.get("/docs").status_code == 404

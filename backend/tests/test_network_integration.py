"""Network (NAT) settings API against real PostgreSQL + Redis."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.api import network as network_api
from rpbx.main import create_app
from rpbx.models import AuditLog

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def test_public_address_setting(client):
    admin = login(client, "admin")
    assert admin.get("/api/settings/network").json() == {"public_address": None}
    resp = admin.put("/api/settings/network", json={"public_address": "127.0.0.1"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "network.invalid_address"
    resp = admin.put("/api/settings/network", json={"public_address": " 203.0.113.7 "})
    assert resp.json() == {"public_address": "203.0.113.7"}
    assert admin.get("/api/settings/network").json() == {"public_address": "203.0.113.7"}
    assert admin.put("/api/settings/network", json={"public_address": ""}).json() == {
        "public_address": None
    }
    rows = asyncio.run(_query(select(AuditLog).where(AuditLog.target == "network")))
    assert [r.details["public_address"]["to"] for r in rows] == ["203.0.113.7", None]

    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/settings/network").status_code == 200
    assert (
        oper.put("/api/settings/network", json={"public_address": "203.0.113.7"}).status_code == 403
    )
    assert oper.post("/api/settings/network/detect").status_code == 403


def test_detect(client, monkeypatch):
    admin = login(client, "admin")

    async def found(server, timeout=3.0):
        return "198.51.100.9"

    monkeypatch.setattr(network_api, "detect_public_address", found)
    assert admin.post("/api/settings/network/detect").json() == {"address": "198.51.100.9"}
    # Detecting never saves anything.
    assert admin.get("/api/settings/network").json() == {"public_address": None}

    async def silent(server, timeout=3.0):
        return None

    monkeypatch.setattr(network_api, "detect_public_address", silent)
    resp = admin.post("/api/settings/network/detect")
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "network.detect_failed"

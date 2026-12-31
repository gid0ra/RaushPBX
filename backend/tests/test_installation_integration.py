"""Name of the installation and the test mark."""

import asyncio

import pytest
from sqlalchemy import select

from rpbx.models import AuditLog

from .test_trunks_integration import _clean, _query, _schema, client, login  # noqa: F401

pytestmark = pytest.mark.integration


def _put(client, name):  # noqa: F811
    return client.put("/api/settings/installation", json={"name": name})


def test_name_and_mark(client, settings):  # noqa: F811
    assert client.get("/api/installation").json() == {"name": "", "test": False}
    assert client.get("/api/settings/installation").status_code == 401
    login(client, "admin")
    before = client.get("/api/settings/installation").json()
    assert before["name"] == "" and before["host_name"]

    name = "<b>شعبه\u200cها</b> & Co"  # noqa: RUF001
    assert _put(client, f"  {name} ").json()["name"] == name
    for bad in ("x" * 41, "two\nlines", "\u202eabc", "x" * 5000):
        assert _put(client, bad).status_code == 422
    client.post("/api/auth/logout")
    settings.test_installation = True  # from the environment, not from the data
    assert client.get("/api/installation").json() == {"name": name, "test": True}

    login(client, "oper")
    assert client.get("/api/settings/installation").json()["name"] == name
    assert _put(client, "x").status_code == 403
    login(client, "admin")
    assert _put(client, "").json()["name"] == ""
    rows = asyncio.run(_query(select(AuditLog).where(AuditLog.target == "installation")))
    assert [r.details["name"] for r in rows] == [{"from": "", "to": name}, {"from": name, "to": ""}]

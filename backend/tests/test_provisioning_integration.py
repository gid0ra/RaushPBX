"""Provisioning server and links against real PostgreSQL + Redis."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.main import create_app
from rpbx.models import AuditLog
from rpbx.provisioning import create_prov_app

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

PHONE_UA = {"User-Agent": "Yealink SIP-T54W 96.86.0.100 00:15:65:ab:cd:ef"}


@pytest.fixture
def lan_settings(settings):
    settings.lan_cidr = "192.0.2.0/24"
    settings.pbx_address = "192.0.2.10"
    return settings


def _flush_limits(settings):
    import redis

    r = redis.Redis.from_url(settings.redis_url)
    for key in r.scan_iter("rpbx:prov:*"):
        r.delete(key)


def _phone(admin):
    for n in ("1001", "1002"):
        admin.post("/api/extensions", json={"number": n, "display_name": f"Desk {n}"})
    resp = admin.post(
        "/api/phones", json={"mac": "001565abcdef", "vendor": "yealink", "extension": "1001"}
    )
    assert resp.status_code == 201 and resp.json()["has_link"], resp.text
    link = admin.get("/api/phones/001565abcdef/provisioning").json()
    assert link["url"].startswith("http://192.0.2.10:8485/p/")
    assert link["file_url"] == link["url"] + "001565abcdef.cfg"
    return link


def _path(url: str) -> str:
    return url.split("8485", 1)[1]


def test_phone_fetches_its_settings(lan_settings):
    _flush_limits(lan_settings)
    with TestClient(create_app(lan_settings)) as api:
        admin = login(api, "admin")
        link = _phone(admin)
        password = admin.get("/api/extensions/1001/secret").json()["password"]
        with TestClient(create_prov_app(lan_settings), client=("192.0.2.50", 5000)) as phone:
            resp = phone.get(_path(link["file_url"]), headers=PHONE_UA)
            assert resp.status_code == 200, resp.text
            assert f"account.1.password = {password}" in resp.text
            assert f"static.auto_provision.server.url = {link['url']}" in resp.text
            assert resp.headers["cache-control"] == "no-store"
            # Other files under the link, other phones' MACs and unknown links: 404.
            assert phone.get(_path(link["url"]) + "y000000000000.cfg").status_code == 404
            other_ua = {"User-Agent": "Yealink SIP-T54W 96.86.0.100 00:15:65:00:00:01"}
            assert phone.get(_path(link["file_url"]), headers=other_ua).status_code == 404
            assert phone.get("/p/" + "A" * 32 + "/001565abcdef.cfg").status_code == 404
            assert phone.get("/").status_code == 404
        listed = admin.get("/api/phones").json()[0]
        assert listed["fetched_ip"] == "192.0.2.50" and listed["fetched_at"]

        # Renewing the link stops the old one; removing it stops all.
        new = admin.post("/api/phones/001565abcdef/provisioning").json()
        assert new["url"] != link["url"] and new["fetched_at"] is None
        with TestClient(create_prov_app(lan_settings), client=("192.0.2.50", 5000)) as phone:
            assert phone.get(_path(link["file_url"]), headers=PHONE_UA).status_code == 404
            assert phone.get(_path(new["file_url"]), headers=PHONE_UA).status_code == 200
            assert admin.delete("/api/phones/001565abcdef/provisioning").status_code == 204
            assert phone.get(_path(new["file_url"]), headers=PHONE_UA).status_code == 404
        assert admin.get("/api/phones/001565abcdef/provisioning").json()["url"] is None
        client_oper = api
        client_oper.post("/api/auth/logout")
        oper = login(client_oper, "oper")
        assert oper.get("/api/phones/001565abcdef/provisioning").status_code == 403
        assert oper.post("/api/phones/001565abcdef/provisioning").status_code == 403

    actions = asyncio.run(_query(select(AuditLog.action).where(AuditLog.action.like("phone.%"))))
    for action in (
        "phone.view_link",
        "phone.provision",
        "phone.provision_refused",
        "phone.renew_link",
        "phone.revoke_link",
    ):
        assert action in actions, action
    assert actions.count("phone.provision") == 2


def test_only_the_lan_and_rate_limited(lan_settings):
    _flush_limits(lan_settings)
    with TestClient(create_app(lan_settings)) as api:
        link = _phone(login(api, "admin"))
    with TestClient(create_prov_app(lan_settings), client=("198.51.100.7", 5000)) as outside:
        assert outside.get(_path(link["file_url"]), headers=PHONE_UA).status_code == 403
    with TestClient(create_prov_app(lan_settings), client=("192.0.2.66", 5000)) as guesser:
        for _ in range(20):
            assert guesser.get("/p/" + "B" * 32 + "/001565abcdef.cfg").status_code == 404
        # After 20 unknown links this address is blocked for a while, even with a good link.
        assert guesser.get(_path(link["file_url"]), headers=PHONE_UA).status_code == 429
    _flush_limits(lan_settings)


def test_softphone_link_works_once(lan_settings):
    _flush_limits(lan_settings)
    with TestClient(create_app(lan_settings)) as api:
        admin = login(api, "admin")
        admin.post("/api/extensions", json={"number": "1001", "display_name": "Desk 1001"})
        password = admin.get("/api/extensions/1001/secret").json()["password"]
        resp = admin.post("/api/phones/softphone/1001")
        assert resp.status_code == 200, resp.text
        link = resp.json()
        assert link["url"].startswith("http://192.0.2.10:8485/s/")
        assert link["qr"].startswith("data:image/svg+xml") and link["expires_in"] == 900
        assert admin.post("/api/phones/softphone/1999").status_code == 404
        # A newer link ends the older one; a new password ends any link.
        older = link
        link = admin.post("/api/phones/softphone/1001").json()
        rotated = admin.post("/api/phones/softphone/1001").json()
        admin.post("/api/extensions/1001/regenerate-secret")
        password = admin.get("/api/extensions/1001/secret").json()["password"]
        link = admin.post("/api/phones/softphone/1001").json()
        api.post("/api/auth/logout")
        assert login(api, "oper").post("/api/phones/softphone/1001").status_code == 403
    with TestClient(create_prov_app(lan_settings), client=("192.0.2.51", 5000)) as app:
        resp = app.get(_path(link["url"]))
        assert resp.status_code == 200
        assert f'<entry name="passwd" overwrite="true">{password}</entry>' in resp.text
        assert app.get(_path(link["url"])).status_code == 404  # used up
        assert app.get(_path(older["url"])).status_code == 404
        assert app.get(_path(rotated["url"])).status_code == 404
    actions = asyncio.run(
        _query(select(AuditLog.action).where(AuditLog.action.like("extension.softphone%")))
    )
    assert sorted(actions) == ["extension.softphone_fetch"] + ["extension.softphone_link"] * 4

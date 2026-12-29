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


def _p237(text: str) -> str:
    return text.split("<P237>")[1].split("</P237>")[0]


def test_grandstream_fetches_again_with_its_own_p237(lan_settings, caplog):
    """The phone adds "/" and the file name to what it has; what it has comes from its file."""
    _flush_limits(lan_settings)
    mac, ua = "c074ad000001", {"User-Agent": "Grandstream Model HW GXP1625 DevId c074ad000001"}
    with TestClient(create_app(lan_settings)) as api:
        admin = login(api, "admin")
        admin.post("/api/extensions", json={"number": "1021", "display_name": "Desk 1021"})
        phone = {"mac": mac, "vendor": "grandstream", "model": "GXP1625", "extension": "1021"}
        assert admin.post("/api/phones", json=phone).status_code == 201
        link = admin.get(f"/api/phones/{mac}/provisioning").json()
        assert not link["url"].endswith("/")
        assert link["file_url"] == f"{link['url']}/cfg{mac}.xml"
        token = link["url"].rsplit("/", 1)[1]
        with TestClient(create_prov_app(lan_settings), client=("192.0.2.50", 5000)) as gs:
            first = gs.get(f"{_path(link['url'])}/cfg{mac}.xml", headers=ua)
            assert first.status_code == 200, first.text
            second = gs.get(f"{_path(_p237(first.text))}/cfg{mac}.xml", headers=ua)
            assert second.status_code == 200 and second.text == first.text
            assert f"http://{_p237(second.text)}" == link["url"]
            # Its firmware server is this one, which has no firmware.
            firmware = first.text.split("<P192>")[1].split("</P192>")[0]
            assert firmware == "192.0.2.10:8485/fw"
            assert gs.get(f"{_path(firmware)}/gxp1600fw.bin", headers=ua).status_code == 404
            # A phone that still has the old P237 with a "/" at the end.
            old = gs.get(f"/p/{token}//cfg{mac}.xml", headers=ua)
            assert old.status_code == 200 and _p237(old.text) == _p237(first.text)
            for path in (
                f"/p/{token}///cfg{mac}.xml",
                f"/p//{token}/cfg{mac}.xml",
                f"//p/{token}/cfg{mac}.xml",
                f"/p/{token}/x/cfg{mac}.xml",
                f"/p/{token}/%2e%2e/cfg{mac}.xml",
                f"/p/{token}/cfg{mac}.xml/",
            ):
                assert gs.get(f"http://testserver{path}", headers=ua).status_code == 404, path
            assert gs.get(f"/p/{token}/cfg.xml", headers=ua).status_code == 404
            assert gs.get("/p/" + "C" * 32 + f"/cfg{mac}.xml", headers=ua).status_code == 404
    rows = asyncio.run(
        _query(
            select(AuditLog.details)
            .where(AuditLog.action == "phone.provision_refused")
            .order_by(AuditLog.id)
        )
    )
    first_row = rows.pop(0)
    assert (first_row["reason"], first_row["file"]) == ("no_firmware", "/fw/gxp1600fw.bin")
    assert [r["reason"] for r in rows] == ["other_path"] * 6 + ["other_file", "unknown_link"]
    assert all(r["via"] == "http" and "<token>" in r["file"] for r in rows)
    assert token not in str(rows) and token not in caplog.text and "C" * 32 not in str(rows)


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

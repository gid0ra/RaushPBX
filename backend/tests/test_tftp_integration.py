"""Cisco 79xx over TFTP: the open/close API and the files rpbx-prov gives, against real
PostgreSQL + Redis (the UDP protocol itself is in test_tftp_unit.py)."""

import asyncio

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.crypto import SecretBox
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog
from rpbx.provisioning import TftpFiles, close_registered_windows

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

MAC = "001ebe123456"
FILE = "SEP001EBE123456.cnf.xml"


class FakeAmi:
    def __init__(self, contacts):
        self.contacts = contacts

    async def pjsip_contacts(self):
        return list(self.contacts)


def _contact(aor, uri, expires):
    return {"Event": "ContactList", "Aor": aor, "Uri": uri, "ExpirationTime": expires}


@pytest.fixture
def lan_settings(settings, tmp_path):
    settings.lan_cidr = "192.0.2.0/24"
    settings.pbx_address = "192.0.2.10"
    settings.tftp_dir = str(tmp_path)
    (tmp_path / "SIP42.9-4-2SR3-1S.loads").write_bytes(b"firmware")
    (tmp_path / "sub").mkdir()
    return settings


def _flush(settings):
    import redis

    r = redis.Redis.from_url(settings.redis_url)
    for key in [*r.scan_iter("rpbx:tftp:*"), *r.scan_iter("rpbx:prov:*")]:
        r.delete(key)


async def _resolve(settings, *requests):
    """Ask rpbx-prov's TFTP resolver for (file, client address) pairs."""
    engine = make_engine(settings.database_url)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        files = TftpFiles(
            settings, make_sessionmaker(engine), redis, SecretBox(settings.secret_key)
        )
        return [await files(name, ip) for name, ip in requests]
    finally:
        await redis.aclose()
        await engine.dispose()


async def _close_registered(settings, ami):
    engine = make_engine(settings.database_url)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        return await close_registered_windows(redis, ami, make_sessionmaker(engine))
    finally:
        await redis.aclose()
        await engine.dispose()


def test_tftp_window_and_files(lan_settings):
    _flush(lan_settings)
    with TestClient(create_app(lan_settings)) as api:
        admin = login(api, "admin")
        admin.post("/api/extensions", json={"number": "1001", "display_name": "Desk 1001"})
        admin.post("/api/extensions", json={"number": "1002", "display_name": "Desk 1002"})
        resp = admin.post(
            "/api/phones",
            json={"mac": MAC, "vendor": "cisco-79xx", "model": "7962", "extension": "1001"},
        )
        assert resp.status_code == 201, resp.text
        assert admin.put(
            f"/api/phones/{MAC}",
            json={"vendor": "cisco-79xx", "model": "7962", "extension": "1001", "firmware": "a/b"},
        ).json()["error"]["code"] == ("phone.invalid_firmware")
        password = admin.get("/api/extensions/1001/secret").json()["password"]

        state = admin.get(f"/api/phones/{MAC}/tftp").json()
        assert state["open"] is False and state["file_name"] == FILE
        assert state["server"] == "192.0.2.10" and state["password_length"] == 24

        # Closed: the phone's own file is refused, common files and firmware are served.
        own, common, firmware, other, escape = asyncio.run(
            _resolve(
                lan_settings,
                (FILE, "192.0.2.50"),
                ("XMLDefault.cnf.xml", "192.0.2.50"),
                ("sip42.9-4-2sr3-1s.loads", "192.0.2.50"),
                ("CTLSEP001EBE123456.tlv", "192.0.2.50"),
                ("../etc/passwd", "192.0.2.50"),
            )
        )
        assert own is None and other is None and escape is None
        assert b"<processNodeName>192.0.2.10</processNodeName>" in common
        assert firmware == b"firmware"

        # Opened while extension 1001 is registered from an old device.
        api.app.state.ami = FakeAmi([_contact("1001", "sip:1001@192.0.2.9:5060", "100")])
        state = admin.post(f"/api/phones/{MAC}/tftp").json()
        assert state["open"] and 890 <= state["expires_in"] <= 900
        assert state["registration_check"] is True
        (own,) = asyncio.run(_resolve(lan_settings, (FILE, "192.0.2.50")))
        assert f"<authPassword>{password}</authPassword>".encode() in own
        state = admin.get(f"/api/phones/{MAC}/tftp").json()
        assert state["fetched_ip"] == "192.0.2.50" and state["open"]
        # Once fetched, the window belongs to that address; the same phone may fetch again.
        other, again = asyncio.run(
            _resolve(lan_settings, (FILE, "192.0.2.66"), (FILE, "192.0.2.50"))
        )
        assert other is None and again is not None

        # The old device refreshing nothing new: still open. The phone registering: closed.
        same = FakeAmi([_contact("1001", "sip:1001@192.0.2.9:5060", "100")])
        assert asyncio.run(_close_registered(lan_settings, same)) == []
        new = FakeAmi([*same.contacts, _contact("1001", "sip:1001@192.0.2.50:5060", "900")])
        assert asyncio.run(_close_registered(lan_settings, new)) == [MAC]
        assert admin.get(f"/api/phones/{MAC}/tftp").json()["open"] is False
        (own,) = asyncio.run(_resolve(lan_settings, (FILE, "192.0.2.50")))
        assert own is None

        # Admin closes; moving the phone to another extension closes too.
        api.app.state.ami = None
        state = admin.post(f"/api/phones/{MAC}/tftp").json()
        assert state["open"] and state["registration_check"] is False
        assert admin.delete(f"/api/phones/{MAC}/tftp").status_code == 204
        assert admin.get(f"/api/phones/{MAC}/tftp").json()["open"] is False
        admin.post(f"/api/phones/{MAC}/tftp")
        admin.put(
            f"/api/phones/{MAC}",
            json={"vendor": "cisco-79xx", "model": "7962", "extension": "1002"},
        )
        assert admin.get(f"/api/phones/{MAC}/tftp").json()["open"] is False

        # A 12-character password for older firmware.
        resp = admin.post("/api/extensions/1002/regenerate-secret?length=12")
        assert resp.status_code == 200 and len(resp.json()["password"]) == 12
        assert admin.post("/api/extensions/1002/regenerate-secret?length=8").status_code == 422
        assert admin.get(f"/api/phones/{MAC}/tftp").json()["password_length"] == 12

        # Only Cisco 79xx phones; operators read but do not open.
        admin.post("/api/phones", json={"mac": "001565abcdef", "vendor": "yealink"})
        assert admin.post("/api/phones/001565abcdef/tftp").json()["error"]["code"] == (
            "phone.not_tftp"
        )
        api.post("/api/auth/logout")
        oper = login(api, "oper")
        assert oper.get(f"/api/phones/{MAC}/tftp").status_code == 200
        assert oper.post(f"/api/phones/{MAC}/tftp").status_code == 403

    actions = asyncio.run(_query(select(AuditLog.action).where(AuditLog.action.like("phone.%"))))
    assert actions.count("phone.tftp_open") == 3
    assert actions.count("phone.tftp_close") == 2  # registered, admin
    assert actions.count("phone.provision") == 2
    assert "phone.provision_refused" in actions
    _flush(lan_settings)

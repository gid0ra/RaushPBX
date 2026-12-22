"""Status API against real PostgreSQL + Redis, with fake ARI/AMI sources."""

import pytest
from fastapi.testclient import TestClient

from rpbx.main import create_app

from .test_extensions_integration import _clean, _schema, as_user  # noqa: F401
from .test_status_unit import CONTACT

pytestmark = pytest.mark.integration


class FakeInfo:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    async def info(self):
        self.calls += 1
        if self.fail:
            raise OSError("down")
        return {
            "system": {"version": "24.0.0", "entity_id": "x"},
            "status": {
                "startup_time": "2026-12-22T06:13:33.291+0000",
                "last_reload_time": "2026-12-22T06:19:26.209+0000",
            },
        }


class FakeContacts:
    def __init__(self, contacts, fail=False):
        self.contacts = contacts
        self.fail = fail
        self.calls = 0

    async def pjsip_contacts(self):
        self.calls += 1
        if self.fail:
            raise OSError("down")
        return self.contacts

    async def pjsip_registrations(self):
        if self.fail:
            raise OSError("down")
        return [
            {
                "Event": "OutboundRegistrationDetail",
                "ObjectName": "trunk-prov1",
                "Status": "Rejected",
            }
        ]


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings.model_copy(update={"status_cache_seconds": 5}))) as c:
        yield c


def _setup(client, info, contacts):
    client.app.state.status_info_source = info
    client.app.state.status_contact_source = contacts
    admin = as_user(client, "admin")
    for n, enabled in (("1001", True), ("1002", True), ("1003", False)):
        admin.post(
            "/api/extensions", json={"number": n, "display_name": f"E{n}", "enabled": enabled}
        )
    admin.post("/api/auth/logout")


def test_status_up(client):
    info, contacts = FakeInfo(), FakeContacts([CONTACT])
    _setup(client, info, contacts)
    oper = as_user(client, "oper")  # read-only role may see status

    resp = oper.get("/api/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["asterisk"]["state"] == "up"
    assert body["asterisk"]["version"] == "24.0.0"
    assert body["asterisk"]["uptime_seconds"] > 0
    assert body["extensions"] == {"total": 3, "enabled": 2, "online": 1}

    items = {i["number"]: i for i in oper.get("/api/status/extensions").json()["items"]}
    assert items["1001"]["state"] == "online"
    assert items["1001"]["contacts"][0]["ip"] == "172.30.20.101"
    assert items["1001"]["contacts"][0]["user_agent"] == "Linphone/5.2"
    assert items["1002"]["state"] == "offline"
    assert items["1003"]["state"] == "disabled"
    assert "secret" not in str(items)

    # Cached for 5 s: repeated calls do not hit Asterisk again.
    oper.get("/api/status")
    oper.get("/api/status/extensions")
    assert info.calls == 1
    assert contacts.calls == 1


def test_status_asterisk_down(client):
    _setup(client, FakeInfo(fail=True), FakeContacts([], fail=True))
    oper = as_user(client, "oper")
    body = oper.get("/api/status").json()
    assert body["asterisk"]["state"] == "down"
    assert body["asterisk"]["error"] == "asterisk.unreachable"
    assert body["extensions"]["online"] is None
    ext = oper.get("/api/status/extensions").json()
    assert ext["asterisk_state"] == "down"
    assert {i["state"] for i in ext["items"]} == {"unknown", "disabled"}


def test_status_unconfigured(client):
    _setup(client, None, None)
    body = as_user(client, "admin").get("/api/status").json()
    assert body["asterisk"]["state"] == "unconfigured"


def test_status_requires_login(client):
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status/extensions").status_code == 401


def test_trunk_status(client):
    contacts = FakeContacts(
        [
            {
                "Event": "ContactList",
                "ObjectName": "trunk-carrier@@ab12",
                "Uri": "sip:203.0.113.10:5060",
                "Status": "Reachable",
                "RoundtripUsec": "20500",
            }
        ]
    )
    client.app.state.status_contact_source = contacts
    admin = as_user(client, "admin")
    body = {"label": "P", "type": "registration", "host": "sip.example.net", "username": "2100"}
    admin.post("/api/trunks", json={"name": "prov1", "password": "Prov-Pass-1", **body})
    admin.post(
        "/api/trunks", json={"name": "carrier", "label": "C", "type": "ip", "host": "203.0.113.10"}
    )
    admin.post(
        "/api/trunks", json={"name": "off", "label": "O", "type": "ip", "host": "203.0.113.11"}
    )
    admin.patch("/api/trunks/off", json={"enabled": False})
    admin.post("/api/auth/logout")

    oper = as_user(client, "oper")
    resp = oper.get("/api/status/trunks")
    assert resp.status_code == 200
    assert resp.json()["asterisk_state"] == "up"
    items = {i["name"]: i for i in resp.json()["items"]}
    assert items["prov1"]["state"] == "rejected"
    assert items["prov1"]["registration"] == "Rejected"
    assert items["carrier"]["state"] == "reachable"
    assert items["carrier"]["rtt_ms"] == 20.5
    assert items["off"]["state"] == "disabled"
    assert "password" not in resp.text and "secret" not in resp.text


def test_trunk_status_asterisk_down(client):
    client.app.state.status_contact_source = FakeContacts([], fail=True)
    admin = as_user(client, "admin")
    admin.post(
        "/api/trunks", json={"name": "carrier", "label": "C", "type": "ip", "host": "203.0.113.10"}
    )
    body = admin.get("/api/status/trunks").json()
    assert body["asterisk_state"] == "down"
    assert body["items"][0]["state"] == "unknown"

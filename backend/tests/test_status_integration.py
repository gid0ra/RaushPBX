"""Status API against real PostgreSQL + Redis, with fake ARI/AMI sources."""

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, text

from rpbx.db import make_engine
from rpbx.main import create_app
from rpbx.models import CallRecord
from rpbx.server_state import ServerMonitor

from .conftest import TEST_DATABASE_URL
from .test_extensions_integration import _clean, _schema, as_user  # noqa: F401
from .test_live_calls_unit import CHANNELS
from .test_status_unit import CONTACT, QUEUE_EVENTS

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

    async def queue_status(self):
        if self.fail:
            raise OSError("down")
        return QUEUE_EVENTS

    async def channels(self):
        if self.fail:
            raise OSError("down")
        return CHANNELS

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
    assert items["1001"]["contacts"][0]["ip"] == "192.168.1.101"
    assert items["1001"]["contacts"][0]["user_agent"] == "Linphone/5.2"
    assert items["1002"]["state"] == "offline"
    assert items["1003"]["state"] == "disabled"
    assert not items["1002"]["has_phone"]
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


def test_queue_status(client):
    client.app.state.status_contact_source = FakeContacts([])
    admin = as_user(client, "admin")
    for n in ("1001", "1002", "1003"):
        admin.post("/api/extensions", json={"number": n, "display_name": f"E{n}"})
    queue = {"number": "2200", "name": "Support", "members": ["1001", "1002", "1003"]}
    assert admin.post("/api/queues", json=queue).status_code == 201
    assert admin.post("/api/queues", json={**queue, "number": "2202"}).status_code == 201
    admin.post("/api/auth/logout")

    oper = as_user(client, "oper")
    resp = oper.get("/api/status/queues")
    assert resp.status_code == 200
    body = resp.json()
    assert body["asterisk_state"] == "up"
    q, other = body["items"]
    assert (q["number"], q["waiting"], q["longest_wait_seconds"]) == ("2200", 2, 41)
    assert (q["completed"], q["abandoned"], q["avg_hold_seconds"]) == (7, 1, 12)
    assert [c["position"] for c in q["callers"]] == [1, 2]
    assert [(m["number"], m["display_name"], m["state"]) for m in q["members"]] == [
        ("1001", "E1001", "available"),
        ("1002", "E1002", "ringing"),
        ("1003", "E1003", "unknown"),  # not in Asterisk's list (e.g. disabled)
    ]
    assert q["members"][0]["last_call_at"].startswith("2026-12-23")
    assert q["members"][1]["last_call_at"] is None
    # A queue Asterisk does not know (yet): no callers, members unknown.
    assert other["waiting"] == 0 and other["longest_wait_seconds"] is None
    assert {m["state"] for m in other["members"]} == {"unknown"}


def test_queue_status_asterisk_down(client):
    client.app.state.status_contact_source = FakeContacts([], fail=True)
    admin = as_user(client, "admin")
    admin.post("/api/extensions", json={"number": "1001", "display_name": "E"})
    admin.post("/api/queues", json={"number": "2200", "name": "Q", "members": ["1001"]})
    body = admin.get("/api/status/queues").json()
    assert body["asterisk_state"] == "down"
    assert body["items"][0]["members"][0]["state"] == "unknown"


def test_live_calls(client):
    _setup(client, FakeInfo(), FakeContacts([]))
    items = as_user(client, "oper").get("/api/status/calls").json()["items"]
    waiting = next(c for c in items if c["state"] == "waiting")
    assert waiting["place"] == {"kind": "queue", "number": "2200", "name": None}
    assert waiting["ringing"] == [{"number": "1002", "name": "E1002"}]
    assert waiting["caller"] == {"number": "09120000001", "name": None}
    assert waiting["trunk"] == "prov1"
    talking = next(c for c in items if c["direction"] == "internal")
    assert (talking["caller"]["name"], talking["other"]["name"]) == ("E1001", "E1002")


def test_live_calls_asterisk_down(client):
    client.app.state.status_contact_source = FakeContacts([], fail=True)
    body = as_user(client, "oper").get("/api/status/calls").json()
    assert (body["asterisk_state"], body["items"]) == ("down", [])


def test_today_counts_in_the_time_zone_of_the_pbx(client):
    zone = ZoneInfo("Asia/Tehran")
    midnight = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)

    def record(key, start, **more):
        return {"linkedid": key, "start": start, "rpbx_direction": "inbound"} | more

    records = [
        record(
            "a", midnight + timedelta(minutes=1), disposition="ANSWERED", dstchannel="PJSIP/1-1"
        ),
        record("b", midnight + timedelta(minutes=59), disposition="NO ANSWER"),
        record("c", midnight - timedelta(minutes=1), disposition="NO ANSWER"),
        record("d", midnight + timedelta(hours=1), disposition="ANSWERED"),
        record("e", midnight, disposition="BUSY", rpbx_direction="outbound"),
    ]

    async def fill():
        engine = make_engine(TEST_DATABASE_URL)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE cdr"))
            for r in records:
                await conn.execute(insert(CallRecord).values(**r))
        await engine.dispose()

    asyncio.run(fill())
    body = as_user(client, "oper").get("/api/status/today").json()
    assert body["timezone"] == "Asia/Tehran"
    assert body["day"] == midnight.date().isoformat()
    counts = ("total", "answered", "inbound", "outbound", "internal", "inbound_missed", "unknown")
    assert [body[k] for k in counts] == [4, 1, 3, 1, 0, 1, 1]
    assert body["hours"] == [
        {"hour": 0, "total": 3, "answered": 1, "inbound_missed": 1},
        {"hour": 1, "total": 1, "answered": 0, "inbound_missed": 0},
    ]


def test_server_state(client, tmp_path):
    client.app.state.server_monitor = ServerMonitor(str(tmp_path))
    body = as_user(client, "oper").get("/api/status/server").json()
    assert 0 <= body["cpu_percent"] <= 100
    assert 0 < body["memory"]["used"] < body["memory"]["total"]
    assert body["disk"]["level"] in ("ok", "warning", "critical")


def test_server_state_unknown_is_null(client, tmp_path):
    client.app.state.server_monitor = ServerMonitor("", proc=tmp_path)
    body = as_user(client, "oper").get("/api/status/server").json()
    assert (body["cpu_percent"], body["memory"], body["disk"]) == (None, None, None)

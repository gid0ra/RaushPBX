"""Call queues API, in-use checks and rendering against real PostgreSQL + Redis."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.asterisk.apply import _queues, _resolver
from rpbx.asterisk.render import RenderedDest, RenderedQueue
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog

from .conftest import TEST_DATABASE_URL
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def _code(resp):
    return resp.json()["error"]["code"]


def _setup(admin):
    for n in ("1001", "1002", "1003"):
        resp = admin.post("/api/extensions", json={"number": n, "display_name": f"Desk {n}"})
        assert resp.status_code == 201, resp.text


SUPPORT = {
    "number": "2200",
    "name": "Support",
    "members": ["1002", "1001"],
    "fallback": {"type": "extension", "target": "1003"},
}


def test_queue_lifecycle(client):
    admin = login(client, "admin")
    _setup(admin)
    resp = admin.post("/api/queues", json=SUPPORT)
    assert resp.status_code == 201, resp.text
    queue = resp.json()
    assert queue["members"] == ["1002", "1001"]
    defaults = ("ringall", 20, 300, 0, 0, True, False)
    assert tuple(queue[k] for k in ("strategy", "ring_time", "max_wait", "max_callers",
                                     "wrapup_time", "music", "announce_position")) == defaults  # fmt: skip
    assert _code(admin.post("/api/queues", json=SUPPORT)) == "queue.exists"

    change = {**SUPPORT, "strategy": "leastrecent", "ring_time": 15, "max_wait": 120,
              "max_callers": 10, "wrapup_time": 30, "music": False, "announce_position": True,
              "fallback": {"type": "hangup"}}  # fmt: skip
    resp = admin.put("/api/queues/2200", json=change)
    assert resp.status_code == 200, resp.text
    got = admin.get("/api/queues/2200").json()
    assert (got["strategy"], got["max_wait"], got["music"]) == ("leastrecent", 120, False)
    assert got["fallback"]["type"] == "hangup"
    # Programs from before v0.10 send only on or off; they do not undo "always".
    assert got["announce"] == "busy" and got["announce_position"] is True
    for sent, announce in (({"announce": "always"}, "always"), ({}, "always"),
                           ({"announce_position": False}, "off")):  # fmt: skip
        got = admin.put("/api/queues/2200", json=change | sent).json()
        assert (got["announce"], got["announce_position"]) == (announce, announce != "off")
    assert admin.put("/api/queues/2200", json=change | {"announce": "x"}).status_code == 422
    assert [q["number"] for q in admin.get("/api/queues").json()] == ["2200"]

    assert admin.delete("/api/queues/2200").status_code == 204
    assert _code(admin.get("/api/queues/2200")) == "queue.not_found"
    actions = [r.action for r in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert actions[-3:] == ["queue.update", "queue.update", "queue.delete"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"number": "2100"}, "queue.invalid_number"),
        ({"number": "2300"}, "queue.invalid_number"),
        ({"members": []}, "group.invalid_members"),
        ({"members": ["1001", "1001"]}, "group.invalid_members"),
        ({"members": ["1009"]}, "destination.unknown_extension"),
        ({"ring_time": 4}, "queue.invalid_ring_time"),
        ({"max_wait": 9}, "queue.invalid_max_wait"),
        ({"max_wait": 3601}, "queue.invalid_max_wait"),
        ({"max_callers": -1}, "queue.invalid_max_callers"),
        ({"wrapup_time": 301}, "queue.invalid_wrapup_time"),
        ({"fallback": {"type": "queue", "target": "2200"}}, "queue.fallback_self"),
        ({"fallback": {"type": "queue", "target": "2201"}}, "destination.unknown_queue"),
        ({"fallback": {"type": "repeat"}}, "destination.invalid"),
    ],
)
def test_queue_validation(client, change, code):
    admin = login(client, "admin")
    _setup(admin)
    resp = admin.post("/api/queues", json={**SUPPORT, **change})
    assert resp.status_code == 422, resp.text
    assert _code(resp) == code


def test_operator_reads_only(client):
    admin = login(client, "admin")
    _setup(admin)
    assert admin.post("/api/queues", json=SUPPORT).status_code == 201
    client.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/queues").status_code == 200
    assert oper.put("/api/queues/2200", json=SUPPORT).status_code == 403
    assert oper.delete("/api/queues/2200").status_code == 403


def test_in_use(client):
    admin = login(client, "admin")
    _setup(admin)
    assert admin.post("/api/queues", json=SUPPORT).status_code == 201
    # A ring group falls back to the queue, the queue falls back to another group.
    group = {"number": "2100", "name": "Sales", "members": ["1001"],
             "fallback": {"type": "queue", "target": "2200"}}  # fmt: skip
    assert admin.post("/api/ring-groups", json=group).status_code == 201
    resp = admin.delete("/api/queues/2200")
    assert _code(resp) == "queue.in_use" and "ring group 2100" in resp.json()["error"]["message"]
    other = {**group, "number": "2101", "fallback": {"type": "hangup"}}
    assert admin.post("/api/ring-groups", json=other).status_code == 201
    assert (
        admin.put(
            "/api/queues/2200", json={**SUPPORT, "fallback": {"type": "group", "target": "2101"}}
        ).status_code
        == 200
    )
    resp = admin.delete("/api/ring-groups/2101")
    assert _code(resp) == "group.in_use" and "queue 2200" in resp.json()["error"]["message"]

    # Inbound route to the queue; members and the fallback extension cannot be deleted.
    resp = admin.post(
        "/api/inbound-routes",
        json={"did": "02155550000", "label": "Support",
              "destination": {"type": "queue", "target": "2200"}},
    )  # fmt: skip
    assert resp.status_code == 201, resp.text
    assert admin.delete("/api/ring-groups/2100").status_code == 204
    resp = admin.delete("/api/queues/2200")
    assert "inbound route 02155550000" in resp.json()["error"]["message"]
    resp = admin.delete("/api/extensions/1002")
    assert _code(resp) == "extension.in_use" and "queue 2200" in resp.json()["error"]["message"]
    assert admin.delete("/api/inbound-routes/02155550000").status_code == 204
    assert admin.delete("/api/queues/2200").status_code == 204
    assert admin.delete("/api/extensions/1002").status_code == 204


async def _render_queues(enabled):
    engine = make_engine(TEST_DATABASE_URL)
    try:
        async with make_sessionmaker(engine)() as db:
            resolve = _resolver(enabled, set(), frozenset(), frozenset({"2200"}))
            return await _queues(db, enabled, resolve)
    finally:
        await engine.dispose()


def test_rendering_skips_disabled_members(client):
    admin = login(client, "admin")
    _setup(admin)
    assert admin.post("/api/queues", json=SUPPORT).status_code == 201
    (queue,) = asyncio.run(_render_queues({"1001"}))
    assert queue == RenderedQueue(
        "2200", ("1001",), "ringall", 20, 300, 0, 0, True, "off", RenderedDest("hangup")
    )


def test_voicemail_destination(client):
    admin = login(client, "admin")
    _setup(admin)
    to_vm = {"type": "voicemail", "target": "1003"}
    # 1003 has no voicemail yet.
    resp = admin.post("/api/queues", json={**SUPPORT, "fallback": to_vm})
    assert _code(resp) == "destination.unknown_voicemail"
    assert admin.patch("/api/extensions/1003", json={"voicemail": True}).status_code == 200
    assert admin.post("/api/queues", json={**SUPPORT, "fallback": to_vm}).status_code == 201
    resp = admin.post(
        "/api/inbound-routes",
        json={"did": "02155550000", "label": "Night", "destination": to_vm},
    )
    assert resp.status_code == 201, resp.text
    assert admin.get("/api/queues/2200").json()["fallback"] == to_vm
    # The extension cannot be deleted while calls go to its mailbox.
    resp = admin.delete("/api/extensions/1003")
    assert _code(resp) == "extension.in_use"
    message = resp.json()["error"]["message"]
    assert "queue 2200 (voicemail)" in message and "inbound route 02155550000" in message
    # Without the mailbox (none given to the resolver here) it renders as hang up.
    (queue,) = asyncio.run(_render_queues({"1001", "1002", "1003"}))
    assert queue.fallback == RenderedDest("hangup")  # no mailbox numbers given to the resolver


async def _render_with_voicemail():
    engine = make_engine(TEST_DATABASE_URL)
    try:
        async with make_sessionmaker(engine)() as db:
            enabled = {"1001", "1002", "1003"}
            resolve = _resolver(
                enabled, set(), frozenset(), frozenset({"2200"}), frozenset({"1003"})
            )
            return await _queues(db, enabled, resolve)
    finally:
        await engine.dispose()


def test_voicemail_destination_renders(client):
    admin = login(client, "admin")
    _setup(admin)
    admin.patch("/api/extensions/1003", json={"voicemail": True})
    to_vm = {"type": "voicemail", "target": "1003"}
    assert admin.post("/api/queues", json={**SUPPORT, "fallback": to_vm}).status_code == 201
    (queue,) = asyncio.run(_render_with_voicemail())
    assert queue.fallback == RenderedDest("voicemail", "1003")
    assert queue.fallback.app() == "Goto(rpbx-voicemail,1003,1)"

"""Ring groups API, in-use checks and rendering against real PostgreSQL + Redis."""

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text

from rpbx.asterisk.apply import _groups, _resolver
from rpbx.asterisk.render import RenderedDest, RenderedGroup
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog, CallRecord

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


SALES = {
    "number": "2100",
    "name": "Sales",
    "members": ["1002", "1001"],
    "fallback": {"type": "extension", "target": "1003"},
}


def test_group_lifecycle(client):
    admin = login(client, "admin")
    _setup(admin)
    resp = admin.post("/api/ring-groups", json=SALES)
    assert resp.status_code == 201, resp.text
    group = resp.json()
    # Members keep their order; defaults filled in.
    assert group["members"] == ["1002", "1001"]
    assert (group["strategy"], group["ring_time"]) == ("ringall", 20)
    assert _code(admin.post("/api/ring-groups", json=SALES)) == "group.exists"

    resp = admin.put(
        "/api/ring-groups/2100",
        json={**SALES, "strategy": "hunt", "ring_time": 15, "fallback": {"type": "hangup"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["strategy"] == "hunt" and resp.json()["fallback"]["type"] == "hangup"
    assert [g["number"] for g in admin.get("/api/ring-groups").json()] == ["2100"]
    assert admin.get("/api/ring-groups/2100").json()["ring_time"] == 15

    assert admin.delete("/api/ring-groups/2100").status_code == 204
    assert _code(admin.get("/api/ring-groups/2100")) == "group.not_found"
    actions = [r.action for r in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert actions[-3:] == ["group.create", "group.update", "group.delete"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"number": "2000"}, "group.invalid_number"),
        ({"number": "2200"}, "group.invalid_number"),
        ({"number": "21000"}, "group.invalid_number"),
        ({"members": []}, "group.invalid_members"),
        ({"members": ["1001", "1001"]}, "group.invalid_members"),
        ({"members": ["1001", "abc"]}, "group.invalid_members"),
        ({"members": ["1009"]}, "destination.unknown_extension"),
        ({"ring_time": 4}, "group.invalid_ring_time"),
        ({"ring_time": 121}, "group.invalid_ring_time"),
        ({"fallback": {"type": "group", "target": "2100"}}, "group.fallback_self"),
        ({"fallback": {"type": "group", "target": "2101"}}, "destination.unknown_group"),
        ({"fallback": {"type": "repeat"}}, "destination.invalid"),
        ({"name": ""}, "trunk.invalid_label"),
    ],
)
def test_group_validation(client, change, code):
    admin = login(client, "admin")
    _setup(admin)
    resp = admin.post("/api/ring-groups", json={**SALES, **change})
    assert resp.status_code == 422, resp.text
    assert _code(resp) == code


def test_strategy_must_be_known(client):
    admin = login(client, "admin")
    _setup(admin)
    assert admin.post("/api/ring-groups", json={**SALES, "strategy": "random"}).status_code == 422


def test_operator_reads_only(client):
    admin = login(client, "admin")
    _setup(admin)
    assert admin.post("/api/ring-groups", json=SALES).status_code == 201
    client.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/ring-groups").status_code == 200
    assert oper.post("/api/ring-groups", json={**SALES, "number": "2101"}).status_code == 403
    assert oper.delete("/api/ring-groups/2100").status_code == 403


def test_in_use(client):
    admin = login(client, "admin")
    _setup(admin)
    assert admin.post("/api/ring-groups", json=SALES).status_code == 201
    # Routes, menus and the default can send calls to a group.
    resp = admin.post(
        "/api/inbound-routes",
        json={
            "did": "02155550000",
            "label": "Sales",
            "destination": {"type": "group", "target": "2100"},
        },
    )
    assert resp.status_code == 201, resp.text
    menu = {
        "number": "2000",
        "name": "Main",
        "options": [{"key": "1", "type": "group", "target": "2100"}],
        "fallback": {"type": "hangup"},
    }
    assert admin.post("/api/menus", json=menu).status_code == 201
    resp = admin.delete("/api/ring-groups/2100")
    assert resp.status_code == 409 and _code(resp) == "group.in_use"
    assert "menu 2000" in resp.json()["error"]["message"]
    assert "inbound route 02155550000" in resp.json()["error"]["message"]

    # Members and the fallback extension cannot be deleted; a menu used as fallback neither.
    assert _code(admin.delete("/api/extensions/1001")) == "extension.in_use"
    assert _code(admin.delete("/api/extensions/1003")) == "extension.in_use"
    assert (
        admin.put(
            "/api/ring-groups/2100", json={**SALES, "fallback": {"type": "menu", "target": "2000"}}
        ).status_code
        == 200
    )
    resp = admin.delete("/api/menus/2000")
    assert _code(resp) == "menu.in_use" and "ring group 2100" in resp.json()["error"]["message"]

    resp = admin.put(
        "/api/settings/calls", json={"inbound_default": {"type": "group", "target": "2100"}}
    )
    assert resp.status_code == 200, resp.text
    assert admin.delete("/api/inbound-routes/02155550000").status_code == 204
    menu["options"] = []
    assert admin.put("/api/menus/2000", json=menu).status_code == 200
    resp = admin.delete("/api/ring-groups/2100")
    assert _code(resp) == "group.in_use" and "default" in resp.json()["error"]["message"]
    assert (
        admin.put("/api/settings/calls", json={"inbound_default": {"type": "hangup"}}).status_code
        == 200
    )
    assert admin.delete("/api/ring-groups/2100").status_code == 204


async def _render_groups(enabled):
    engine = make_engine(TEST_DATABASE_URL)
    try:
        async with make_sessionmaker(engine)() as db:
            return await _groups(
                db, enabled, _resolver(enabled, set(), frozenset({"2100", "2101"}))
            )
    finally:
        await engine.dispose()


def test_rendering_skips_disabled_members(client):
    admin = login(client, "admin")
    _setup(admin)
    assert admin.post("/api/ring-groups", json=SALES).status_code == 201
    hunt = {**SALES, "number": "2101", "members": ["1003"], "strategy": "hunt",
            "fallback": {"type": "group", "target": "2100"}}  # fmt: skip
    assert admin.post("/api/ring-groups", json=hunt).status_code == 201
    # 1002 disabled, 1003 disabled: group 2100 rings 1001 only and its fallback hangs up.
    groups = sorted(asyncio.run(_render_groups({"1001"})), key=lambda g: g.number)
    assert groups == [
        RenderedGroup("2100", ("1001",), "ringall", 20, RenderedDest("hangup")),
        RenderedGroup("2101", (), "hunt", 20, RenderedDest("group", "2100")),
    ]


async def _insert_cdr():
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE cdr"))
        await conn.execute(
            insert(CallRecord).values(
                linkedid="G",
                start=datetime(2026, 12, 23, 9, tzinfo=UTC),
                answer=datetime(2026, 12, 23, 9, 0, 5, tzinfo=UTC),
                end=datetime(2026, 12, 23, 9, 1, tzinfo=UTC),
                disposition="ANSWERED",
                billsec=55,
                dstchannel="PJSIP/1002-0000002a",
                rpbx_direction="inbound",
                rpbx_from="09123334444",
                rpbx_to="02155550000",
                rpbx_trunk="trunk-sim",
                rpbx_ivr="2100",
            )
        )
    await engine.dispose()


def test_call_record_shows_the_member_that_answered(client):
    asyncio.run(_insert_cdr())
    admin = login(client, "admin")
    (call,) = admin.get("/api/cdr?menu=2100").json()["items"]
    assert call["extension"] == "1002"
    assert call["menus"] == [{"number": "2100", "keys": []}]

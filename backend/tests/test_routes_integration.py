"""Outbound routes API and caller ID fields against real PostgreSQL + Redis."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.main import create_app
from rpbx.models import AuditLog

from .test_trunks_integration import REG, _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

IP = {"name": "prov2", "label": "Backup", "type": "ip", "host": "203.0.113.10"}
ROUTE = {
    "name": "outside",
    "label": "Outside calls",
    "patterns": [{"prefix": "9", "match": "x."}],
    "trunks": ["prov1", "prov2"],
}


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def _trunks(admin):
    assert admin.post("/api/trunks", json={**REG, "caller_id": "02155550000"}).status_code == 201
    assert admin.post("/api/trunks", json=IP).status_code == 201


def test_route_crud_and_order(client):
    admin = login(client, "admin")
    _trunks(admin)
    resp = admin.post("/api/outbound-routes", json=ROUTE)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["patterns"] == [{"prefix": "9", "match": "X.", "prepend": ""}]
    assert body["trunks"] == ["prov1", "prov2"]
    assert body["position"] == 100

    intl = {**ROUTE, "name": "intl", "position": 10, "trunks": ["prov2"]}
    intl["patterns"] = [{"prefix": "9", "match": "00X."}]
    assert admin.post("/api/outbound-routes", json=intl).status_code == 201
    assert [r["name"] for r in admin.get("/api/outbound-routes").json()] == ["intl", "outside"]

    resp = admin.patch("/api/outbound-routes/outside", json={"trunks": ["prov2", "prov1"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["trunks"] == ["prov2", "prov1"]
    resp = admin.patch("/api/outbound-routes/outside", json={"position": 5, "enabled": False})
    assert resp.json()["enabled"] is False
    assert [r["name"] for r in admin.get("/api/outbound-routes").json()] == ["outside", "intl"]

    assert admin.post("/api/outbound-routes", json=ROUTE).status_code == 409
    assert admin.delete("/api/outbound-routes/intl").status_code == 204
    assert admin.get("/api/outbound-routes/intl").status_code == 404

    actions = [a.action for a in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert actions.count("route.create") == 2
    assert "route.update" in actions and "route.delete" in actions


def test_deleting_a_trunk_removes_it_from_routes(client):
    admin = login(client, "admin")
    _trunks(admin)
    admin.post("/api/outbound-routes", json=ROUTE)
    assert admin.delete("/api/trunks/prov1").status_code == 204
    assert admin.get("/api/outbound-routes/outside").json()["trunks"] == ["prov2"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"name": "Bad Name"}, "route.invalid_name"),
        ({"patterns": []}, "route.invalid_patterns"),
        ({"patterns": [{"prefix": "9", "match": "X.;"}]}, "route.invalid_match"),
        ({"patterns": [{"prefix": "9a", "match": "X."}]}, "route.invalid_prefix"),
        ({"patterns": [{"match": "X.", "prepend": "0-1"}]}, "route.invalid_prepend"),
        ({"trunks": []}, "route.invalid_trunks"),
        ({"trunks": ["prov1", "prov1"]}, "route.invalid_trunks"),
        ({"trunks": ["nope"]}, "route.unknown_trunk"),
    ],
)
def test_route_validation(client, change, code):
    admin = login(client, "admin")
    _trunks(admin)
    resp = admin.post("/api/outbound-routes", json={**ROUTE, **change})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == code


def test_operator_reads_only(client):
    admin = login(client, "admin")
    _trunks(admin)
    admin.post("/api/outbound-routes", json=ROUTE)
    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/outbound-routes").status_code == 200
    assert oper.post("/api/outbound-routes", json={**ROUTE, "name": "x2"}).status_code == 403
    assert oper.patch("/api/outbound-routes/outside", json={"enabled": False}).status_code == 403
    assert oper.delete("/api/outbound-routes/outside").status_code == 403


def test_caller_ids(client):
    admin = login(client, "admin")
    _trunks(admin)
    assert admin.get("/api/trunks/prov1").json()["caller_id"] == "02155550000"
    resp = admin.patch("/api/trunks/prov1", json={"caller_id": "12;3"})
    assert resp.json()["error"]["code"] == "trunk.invalid_caller_id"
    assert admin.patch("/api/trunks/prov1", json={"caller_id": ""}).json()["caller_id"] is None

    resp = admin.post(
        "/api/extensions",
        json={"number": "1010", "display_name": "Desk", "outbound_caller_id": "+982155550001"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["outbound_caller_id"] == "+982155550001"
    resp = admin.patch("/api/extensions/1010", json={"outbound_caller_id": "x"})
    assert resp.json()["error"]["code"] == "extension.invalid_caller_id"
    resp = admin.patch("/api/extensions/1010", json={"outbound_caller_id": ""})
    assert resp.json()["outbound_caller_id"] is None


def test_call_permission_default_and_audit(client):
    admin = login(client, "admin")
    resp = admin.post("/api/extensions", json={"number": "1010", "display_name": "Desk"})
    assert resp.json()["call_permission"] == "national"  # default: up to national, no international
    resp = admin.patch("/api/extensions/1010", json={"call_permission": "international"})
    assert resp.json()["call_permission"] == "international"
    resp = admin.patch("/api/extensions/1010", json={"call_permission": "everything"})
    assert resp.json()["error"]["code"] == "extension.invalid_call_permission"
    rows = asyncio.run(_query(select(AuditLog).where(AuditLog.action == "extension.update")))
    assert rows[-1].details["call_permission"] == {"from": "national", "to": "international"}
    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.patch("/api/extensions/1010", json={"call_permission": "local"}).status_code == 403


def test_call_settings(client):
    admin = login(client, "admin")
    defaults = {
        "max_outbound_calls": None,
        "inbound_default": {"type": "extension", "target": "1001"},
        "inbound_default_extension": "1001",
        "timezone": "Asia/Tehran",
        "call_waiting": True,
        "call_messages": False,
        "call_messages_missing": [],
        "survey": False,
        "survey_missing": ["rpbx-survey-ask", "rpbx-survey-thanks", "rpbx-survey-invalid"],
    }
    assert admin.get("/api/settings/calls").json() == defaults
    resp = admin.put("/api/settings/calls", json={"max_outbound_calls": 4})
    assert resp.json() == {**defaults, "max_outbound_calls": 4}
    resp = admin.put("/api/settings/calls", json={"max_outbound_calls": 0})
    assert resp.json()["error"]["code"] == "settings.invalid_max_outbound_calls"
    assert admin.put("/api/settings/calls", json={"max_outbound_calls": None}).status_code == 200
    assert admin.get("/api/settings/calls").json() == defaults

    resp = admin.put("/api/settings/calls", json={"inbound_default_extension": "1010"})
    assert resp.json()["error"]["code"] == "destination.unknown_extension"
    admin.post("/api/extensions", json={"number": "1010", "display_name": "Desk"})
    resp = admin.put("/api/settings/calls", json={"inbound_default_extension": "1010"})
    assert resp.json()["inbound_default_extension"] == "1010"
    resp = admin.put("/api/settings/calls", json={"inbound_default_extension": ""})
    assert resp.json()["inbound_default_extension"] is None  # refuse unknown numbers
    assert resp.json()["inbound_default"] == {"type": "hangup", "target": None}
    resp = admin.put(
        "/api/settings/calls", json={"inbound_default": {"type": "menu", "target": "2000"}}
    )
    assert resp.json()["error"]["code"] == "destination.unknown_menu"
    assert admin.post("/api/menus", json={"number": "2000", "name": "Main"}).status_code == 201
    resp = admin.put(
        "/api/settings/calls", json={"inbound_default": {"type": "menu", "target": "2000"}}
    )
    assert resp.json()["inbound_default"] == {"type": "menu", "target": "2000"}
    assert resp.json()["inbound_default_extension"] is None
    assert admin.delete("/api/menus/2000").json()["error"]["code"] == "menu.in_use"
    resp = admin.put("/api/settings/calls", json={"inbound_default": {"type": "repeat"}})
    assert resp.json()["error"]["code"] == "destination.invalid"
    resp = admin.put("/api/settings/calls", json={"inbound_default_extension": "1010"})
    assert resp.json()["inbound_default"] == {"type": "extension", "target": "1010"}
    assert admin.get("/api/settings/calls").json()["max_outbound_calls"] is None

    rows = asyncio.run(_query(select(AuditLog).where(AuditLog.action == "settings.update")))
    assert len(rows) == 6  # limit set and cleared, default 1010, hang up, menu, 1010
    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/settings/calls").status_code == 200
    assert oper.put("/api/settings/calls", json={"max_outbound_calls": 1}).status_code == 403


def test_inbound_routes(client):
    admin = login(client, "admin")
    admin.post("/api/extensions", json={"number": "1010", "display_name": "Desk"})
    admin.post("/api/extensions", json={"number": "1011", "display_name": "Sales"})
    body = {"did": "021 5555-0000", "label": "Main number", "extension": "1010"}
    resp = admin.post("/api/inbound-routes", json=body)
    assert resp.status_code == 201, resp.text
    assert resp.json()["did"] == "02155550000"
    assert admin.post("/api/inbound-routes", json=body).status_code == 409
    resp = admin.post("/api/inbound-routes", json={**body, "did": "+98215", "extension": "1999"})
    assert resp.json()["error"]["code"] == "destination.unknown_extension"
    resp = admin.post("/api/inbound-routes", json={**body, "did": "02x"})
    assert resp.json()["error"]["code"] == "inbound.invalid_did"

    resp = admin.patch("/api/inbound-routes/02155550000", json={"extension": "1011"})
    assert resp.json()["extension"] == "1011"
    assert resp.json()["destination"] == {"type": "extension", "target": "1011"}

    # Voice menus and hang up as destinations.
    assert admin.post("/api/menus", json={"number": "2000", "name": "Main"}).status_code == 201
    menu = {"type": "menu", "target": "2000"}
    resp = admin.post(
        "/api/inbound-routes", json={"did": "0215", "label": "IVR", "destination": menu}
    )
    assert resp.status_code == 201, resp.text
    assert (resp.json()["destination"], resp.json()["extension"]) == (menu, None)
    assert admin.delete("/api/menus/2000").json()["error"]["code"] == "menu.in_use"
    resp = admin.patch("/api/inbound-routes/0215", json={"destination": {"type": "hangup"}})
    assert resp.json()["destination"] == {"type": "hangup", "target": None}
    assert admin.delete("/api/menus/2000").status_code == 204
    for bad, code in [
        ({"type": "repeat"}, "destination.invalid"),
        ({"type": "menu", "target": "2001"}, "destination.unknown_menu"),
        ({"type": "extension"}, "destination.invalid"),
    ]:
        resp = admin.patch("/api/inbound-routes/0215", json={"destination": bad})
        assert resp.json()["error"]["code"] == code
    resp = admin.post("/api/inbound-routes", json={"did": "0216", "label": "None"})
    assert resp.json()["error"]["code"] == "destination.invalid"
    assert admin.delete("/api/inbound-routes/0215").status_code == 204
    assert [r["did"] for r in admin.get("/api/inbound-routes").json()] == ["02155550000"]
    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/inbound-routes/02155550000").status_code == 200
    assert oper.delete("/api/inbound-routes/02155550000").status_code == 403
    oper.post("/api/auth/logout")
    admin = login(client, "admin")
    assert admin.delete("/api/inbound-routes/02155550000").status_code == 204
    actions = [a.action for a in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert {"inbound.create", "inbound.update", "inbound.delete"} <= set(actions)

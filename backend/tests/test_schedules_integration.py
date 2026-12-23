"""Office hours API, inbound routes with office hours, and their rendering."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.main import create_app
from rpbx.models import AuditLog

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

ALWAYS = [
    {"days": ["sun", "mon", "tue", "wed", "thu", "fri", "sat"], "start": "00:00", "end": "24:00"}
]
OFFICE = {
    "name": "Office",
    "ranges": [
        {"days": ["wed", "sat", "sun", "mon", "tue"], "start": "08:00", "end": "16:00"},
        {"days": ["thu"], "start": "08:00", "end": "12:00"},
    ],
    "holidays": [{"date": "2027-03-22", "label": "Nowruz 2"}, {"date": "2027-03-21"}],
}


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def _code(resp):
    return resp.json()["error"]["code"]


def test_schedule_lifecycle(client):
    admin = login(client, "admin")
    resp = admin.post("/api/schedules", json=OFFICE)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    sid = body["id"]
    assert body["ranges"][0]["days"] == ["sun", "mon", "tue", "wed", "sat"]
    assert [h["date"] for h in body["holidays"]] == ["2027-03-21", "2027-03-22"]
    assert body["timezone"] == "Asia/Tehran"
    assert isinstance(body["open_now"], bool)
    assert _code(admin.post("/api/schedules", json=OFFICE)) == "schedule.exists"

    body = admin.put(
        f"/api/schedules/{sid}", json={**OFFICE, "ranges": ALWAYS, "holidays": []}
    ).json()
    assert body["open_now"] is True
    closed = admin.put(f"/api/schedules/{sid}", json={"name": "Closed", "ranges": []}).json()
    assert closed["open_now"] is False
    assert [s["name"] for s in admin.get("/api/schedules").json()] == ["Closed"]

    # Time zone setting
    resp = admin.put("/api/settings/calls", json={"timezone": "Europe/Berlin"})
    assert resp.json()["timezone"] == "Europe/Berlin"
    assert admin.get(f"/api/schedules/{sid}").json()["timezone"] == "Europe/Berlin"
    assert _code(admin.put("/api/settings/calls", json={"timezone": "Mars/Base"})) == (
        "settings.invalid_timezone"
    )

    # Inbound route with office hours
    admin.post("/api/extensions", json={"number": "1001", "display_name": "Desk"})
    route = {"did": "0215", "label": "Main", "extension": "1001", "schedule_id": sid}
    assert _code(admin.post("/api/inbound-routes", json=route)) == "inbound.closed_needed"
    bad = {**route, "schedule_id": 999, "closed_destination": {"type": "hangup"}}
    assert _code(admin.post("/api/inbound-routes", json=bad)) == "inbound.unknown_schedule"
    route["closed_destination"] = {"type": "extension", "target": "1009"}
    assert _code(admin.post("/api/inbound-routes", json=route)) == "destination.unknown_extension"
    route["closed_destination"] = {"type": "hangup"}
    body = admin.post("/api/inbound-routes", json=route).json()
    assert (body["schedule_id"], body["closed_destination"]) == (
        sid,
        {"type": "hangup", "target": None},
    )
    assert _code(admin.delete(f"/api/schedules/{sid}")) == "schedule.in_use"

    # Changing only the closed destination keeps the schedule, and the other way round.
    # A menu used only for closed times cannot be deleted either.
    assert admin.post("/api/menus", json={"number": "2000", "name": "Closed"}).status_code == 201
    patch = {"closed_destination": {"type": "menu", "target": "2000"}}
    assert admin.patch("/api/inbound-routes/0215", json=patch).status_code == 200
    assert _code(admin.delete("/api/menus/2000")) == "menu.in_use"
    patch = {"closed_destination": {"type": "extension", "target": "1001"}}
    body = admin.patch("/api/inbound-routes/0215", json=patch).json()
    assert (body["schedule_id"], body["closed_destination"]["target"]) == (sid, "1001")
    body = admin.patch("/api/inbound-routes/0215", json={"label": "Main 2"}).json()
    assert body["schedule_id"] == sid
    body = admin.patch("/api/inbound-routes/0215", json={"schedule_id": None}).json()
    assert (body["schedule_id"], body["closed_destination"]) == (None, None)
    assert admin.delete(f"/api/schedules/{sid}").status_code == 204
    assert admin.delete("/api/menus/2000").status_code == 204

    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/schedules").status_code == 200
    assert oper.post("/api/schedules", json=OFFICE).status_code == 403
    oper.post("/api/auth/logout")

    actions = [r.action for r in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert [a for a in actions if a.startswith("schedule.")] == [
        "schedule.create",
        "schedule.update",
        "schedule.update",
        "schedule.delete",
    ]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"name": ""}, "trunk.invalid_label"),
        (
            {"ranges": [{"days": ["sat"], "start": "16:00", "end": "08:00"}]},
            "schedule.invalid_time",
        ),
        ({"ranges": [{"days": [], "start": "08:00", "end": "16:00"}]}, "schedule.invalid_days"),
        ({"holidays": [{"date": "2027-13-01"}]}, "schedule.invalid_date"),
        ({"holidays": [{"date": "2027-03-21"}, {"date": "2027-03-21"}]}, "schedule.duplicate_date"),
    ],
)
def test_schedule_validation(client, change, code):
    admin = login(client, "admin")
    resp = admin.post("/api/schedules", json={**OFFICE, **change})
    assert resp.status_code in (409, 422), resp.text
    assert _code(resp) == code

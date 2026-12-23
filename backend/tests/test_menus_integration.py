"""Voice menus API and their rendering against real PostgreSQL + Redis."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.asterisk.apply import _menus, _resolver
from rpbx.asterisk.render import RenderedDest
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog, Menu, Sound

from .conftest import TEST_DATABASE_URL
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def _setup(admin):
    for n in ("1001", "1002"):
        resp = admin.post("/api/extensions", json={"number": n, "display_name": f"Desk {n}"})
        assert resp.status_code == 201, resp.text
    return admin.post("/api/sounds", json={"label": "Welcome"}).json()["id"]


def _code(resp):
    return resp.json()["error"]["code"]


MAIN = {
    "number": "2000",
    "name": "Main menu",
    "options": [
        {"key": "2", "type": "extension", "target": "1002"},
        {"key": "1", "type": "extension", "target": "1001"},
        {"key": "0", "type": "repeat"},
    ],
    "fallback": {"type": "extension", "target": "1001"},
}


def test_menu_lifecycle(client):
    admin = login(client, "admin")
    sound = _setup(admin)
    resp = admin.post("/api/menus", json={**MAIN, "greeting_sound_id": sound})
    assert resp.status_code == 201, resp.text
    menu = resp.json()
    # Keys come back in keypad order; defaults filled in.
    assert [o["key"] for o in menu["options"]] == ["1", "2", "0"]
    assert (menu["timeout"], menu["tries"], menu["direct_dial"]) == (5, 3, False)
    assert menu["greeting_sound_id"] == sound
    assert admin.post("/api/menus", json=MAIN).status_code == 409

    # A second menu leading to the first, and to itself.
    sub = {
        "number": "2001",
        "name": "Sales",
        "options": [
            {"key": "*", "type": "menu", "target": "2000"},
            {"key": "#", "type": "menu", "target": "2001"},
        ],
    }
    assert admin.post("/api/menus", json=sub).status_code == 201
    assert _code(admin.delete("/api/menus/2000")) == "menu.in_use"

    # Changes
    changed = {
        **MAIN,
        "greeting_sound_id": sound,
        "timeout": 10,
        "tries": 1,
        "direct_dial": True,
        "options": [],
    }
    changed.pop("number")
    body = admin.put("/api/menus/2000", json=changed).json()
    assert (body["timeout"], body["tries"], body["direct_dial"], body["options"]) == (
        10,
        1,
        True,
        [],
    )
    assert [m["number"] for m in admin.get("/api/menus").json()] == ["2000", "2001"]

    # What uses a sound, an extension or a menu cannot be deleted.
    assert _code(admin.delete(f"/api/sounds/{sound}")) == "sound.in_use"
    assert _code(admin.delete("/api/extensions/1001")) == "extension.in_use"
    assert admin.delete("/api/extensions/1002").status_code == 204  # no longer used

    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/menus/2000").status_code == 200
    assert oper.post("/api/menus", json={**MAIN, "number": "2005"}).status_code == 403
    assert oper.put("/api/menus/2000", json=changed).status_code == 403
    assert oper.delete("/api/menus/2001").status_code == 403
    oper.post("/api/auth/logout")

    admin = login(client, "admin")
    assert admin.delete("/api/menus/2001").status_code == 204
    assert admin.delete("/api/menus/2000").status_code == 204
    assert admin.get("/api/menus/2000").status_code == 404
    actions = [r.action for r in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert [a for a in actions if a.startswith("menu.")] == [
        "menu.create",
        "menu.create",
        "menu.update",
        "menu.delete",
        "menu.delete",
    ]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"number": "1999"}, "menu.invalid_number"),
        ({"number": "2100"}, "menu.invalid_number"),
        ({"name": "a;b"}, "trunk.invalid_label"),
        ({"timeout": 0}, "menu.invalid_timeout"),
        ({"tries": 6}, "menu.invalid_tries"),
        ({"greeting_sound_id": 999}, "menu.unknown_sound"),
        ({"options": [{"key": "a", "type": "hangup"}]}, "menu.invalid_key"),
        (
            {"options": [{"key": "1", "type": "hangup"}, {"key": "1", "type": "repeat"}]},
            "menu.duplicate_key",
        ),
        ({"options": [{"key": "1", "type": "extension"}]}, "destination.invalid"),
        (
            {"options": [{"key": "1", "type": "extension", "target": "1777"}]},
            "destination.unknown_extension",
        ),
        (
            {"options": [{"key": "1", "type": "menu", "target": "2050"}]},
            "destination.unknown_menu",
        ),
        ({"fallback": {"type": "repeat"}}, "destination.invalid"),
    ],
)
def test_menu_validation(client, change, code):
    admin = login(client, "admin")
    _setup(admin)
    resp = admin.post("/api/menus", json={**MAIN, **change})
    assert resp.status_code == 422, resp.text
    assert _code(resp) == code


async def _render_menus(enabled):
    engine = make_engine(TEST_DATABASE_URL)
    try:
        async with make_sessionmaker(engine)() as db:
            sound = await db.scalar(select(Sound))
            sound.duration_ms = 1000  # the greeting has audio, the other sound not
            await db.commit()
            menus = set(await db.scalars(select(Menu.number)))
            return sound.id, await _menus(db, _resolver(enabled, menus))
    finally:
        await engine.dispose()


def test_rendering_falls_back_to_hangup(client):
    admin = login(client, "admin")
    sound = _setup(admin)
    other = admin.post("/api/sounds", json={"label": "Silent"}).json()["id"]
    body = {**MAIN, "greeting_sound_id": sound, "invalid_sound_id": other}
    assert admin.post("/api/menus", json=body).status_code == 201
    sid, (menu,) = asyncio.run(_render_menus({"1001"}))  # 1002 disabled or gone
    assert menu.greeting == sid
    assert menu.invalid is None
    assert dict(menu.options) == {
        "1": RenderedDest("extension", "1001"),
        "2": RenderedDest("hangup"),
        "0": RenderedDest("repeat"),
    }
    assert menu.fallback == RenderedDest("extension", "1001")

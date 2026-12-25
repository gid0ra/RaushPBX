"""Extensions API against real PostgreSQL + Redis."""

import asyncio

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from rpbx.auth.passwords import hash_password
from rpbx.db import make_engine, make_sessionmaker
from rpbx.db.migrate import upgrade
from rpbx.main import create_app
from rpbx.models import AuditLog, Extension, Role, User

from .conftest import TEST_DATABASE_URL, TEST_REDIS_URL

pytestmark = pytest.mark.integration

PW = "s3cret-password-123"


async def _reset() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE audit_log, users, extensions, trunks, outbound_routes, inbound_routes, app_settings,"
                " menus, sounds, schedules, ring_groups, call_queues, phones"
                " RESTART IDENTITY CASCADE"
            )
        )
    async with make_sessionmaker(engine)() as db:
        db.add(User(username="admin", password_hash=hash_password(PW), role=Role.admin))
        db.add(User(username="oper", password_hash=hash_password(PW), role=Role.operator))
        await db.commit()
    await engine.dispose()
    r = aioredis.from_url(TEST_REDIS_URL)
    await r.flushdb()
    await r.aclose()


async def _query(stmt):
    engine = make_engine(TEST_DATABASE_URL)
    async with make_sessionmaker(engine)() as db:
        rows = (await db.scalars(stmt)).all()
    await engine.dispose()
    return list(rows)


@pytest.fixture(scope="module", autouse=True)
def _schema():
    upgrade(TEST_DATABASE_URL)


@pytest.fixture(autouse=True)
def _clean():
    asyncio.run(_reset())


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def as_user(client, username):
    resp = client.post("/api/auth/login", json={"username": username, "password": PW})
    assert resp.status_code == 200
    return client


@pytest.fixture
def admin(client):
    return as_user(client, "admin")


def create(client, number="1010", **kw):
    return client.post("/api/extensions", json={"number": number, "display_name": "Desk", **kw})


def test_create_generates_password_and_stores_it_encrypted(admin):
    resp = create(admin)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["number"] == "1010" and body["enabled"] is True
    password = body["password"]
    assert len(password) == 24
    (stored,) = asyncio.run(_query(select(Extension.secret_enc)))
    assert password not in stored


def test_create_with_own_password(admin):
    resp = create(admin, password="MyOwnStrongPass1234")
    assert resp.json()["password"] == "MyOwnStrongPass1234"


@pytest.mark.parametrize(
    ("payload", "status", "code"),
    [
        ({"number": "999"}, 422, "extension.out_of_range"),
        ({"number": "2000"}, 422, "extension.out_of_range"),
        ({"number": "1011", "password": "weak"}, 422, "extension.weak_password"),
        ({"number": "1012", "display_name": 'a"b'}, 422, "extension.invalid_name"),
    ],
)
def test_create_validation(admin, payload, status, code):
    body = {"display_name": "Desk", **payload}
    resp = admin.post("/api/extensions", json=body)
    assert resp.status_code == status
    assert resp.json()["error"]["code"] == code


def test_duplicate_number(admin):
    create(admin)
    resp = create(admin)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "extension.exists"


def test_list_search_and_paging(admin):
    for n, name in [("1001", "Reception"), ("1002", "پذیرش"), ("1003", "Sales")]:
        admin.post("/api/extensions", json={"number": n, "display_name": name})
    page = admin.get("/api/extensions", params={"page_size": 2}).json()
    assert page["total"] == 3 and [e["number"] for e in page["items"]] == ["1001", "1002"]
    assert "password" not in page["items"][0]
    assert admin.get("/api/extensions", params={"search": "پذیر"}).json()["total"] == 1
    assert admin.get("/api/extensions", params={"search": "sales"}).json()["total"] == 1
    assert admin.get("/api/extensions", params={"search": "100"}).json()["total"] == 3


def test_update_and_delete(admin):
    create(admin)
    resp = admin.patch("/api/extensions/1010", json={"display_name": "Boss", "enabled": False})
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "Boss" and resp.json()["enabled"] is False
    assert admin.delete("/api/extensions/1010").status_code == 204
    assert admin.get("/api/extensions/1010").status_code == 404


def test_reveal_and_regenerate_are_audited(admin):
    original = create(admin).json()["password"]
    assert admin.get("/api/extensions/1010/secret").json()["password"] == original
    new = admin.post("/api/extensions/1010/regenerate-secret").json()["password"]
    assert new != original
    assert admin.get("/api/extensions/1010/secret").json()["password"] == new
    actions = asyncio.run(_query(select(AuditLog.action).order_by(AuditLog.id)))
    assert actions == [
        "auth.login",
        "extension.create",
        "extension.reveal_secret",
        "extension.regenerate_secret",
        "extension.reveal_secret",
    ]


def test_operator_read_only(client):
    as_user(client, "admin")
    create(client)
    client.post("/api/auth/logout")
    as_user(client, "oper")
    assert client.get("/api/extensions").status_code == 200
    assert client.get("/api/extensions/1010").status_code == 200
    for method, url in [
        ("post", "/api/extensions"),
        ("patch", "/api/extensions/1010"),
        ("delete", "/api/extensions/1010"),
        ("get", "/api/extensions/1010/secret"),
        ("post", "/api/extensions/1010/regenerate-secret"),
    ]:
        resp = client.request(method.upper(), url, json={"number": "1020", "display_name": "x"})
        assert resp.status_code == 403, (method, url)


def test_requires_login(client):
    assert client.get("/api/extensions").status_code == 401


def test_voicemail_pin(admin):
    created = create(admin, voicemail=True).json()
    assert created["voicemail"] is True
    pin = admin.get("/api/extensions/1010/voicemail-pin").json()["pin"]
    assert len(pin) == 6 and pin.isdigit()
    # A PIN of 4-8 digits only.
    resp = admin.patch("/api/extensions/1010", json={"voicemail_pin": "123456789"})
    assert resp.status_code == 422
    for bad in ("123", "12a4", "+1234"):
        resp = admin.patch("/api/extensions/1010", json={"voicemail_pin": bad})
        assert resp.json()["error"]["code"] == "extension.invalid_voicemail_pin"
    for trivial in ("1010", "0000", "1234", "98765", "23456789"):
        resp = admin.patch("/api/extensions/1010", json={"voicemail_pin": trivial})
        assert resp.json()["error"]["code"] == "extension.trivial_voicemail_pin"
    assert admin.patch("/api/extensions/1010", json={"voicemail_pin": "0042"}).status_code == 200
    assert admin.get("/api/extensions/1010/voicemail-pin").json()["pin"] == "0042"
    new = admin.post("/api/extensions/1010/regenerate-voicemail-pin").json()["pin"]
    assert new != "0042" and len(new) == 6
    # Turning voicemail off keeps the PIN for later.
    off = admin.patch("/api/extensions/1010", json={"voicemail": False}).json()
    assert off["voicemail"] is False
    assert admin.get("/api/extensions/1010/voicemail-pin").json()["pin"] == new
    # Without voicemail there is no PIN until it is turned on.
    create(admin, "1011")
    resp = admin.get("/api/extensions/1011/voicemail-pin")
    assert resp.json()["error"]["code"] == "extension.no_voicemail"
    assert admin.patch("/api/extensions/1011", json={"voicemail": True}).json()["voicemail"]
    assert len(admin.get("/api/extensions/1011/voicemail-pin").json()["pin"]) == 6
    assert create(admin, "1012", voicemail=True, voicemail_pin="9176").status_code == 201
    assert admin.get("/api/extensions/1012/voicemail-pin").json()["pin"] == "9176"
    actions = asyncio.run(_query(select(AuditLog.action).order_by(AuditLog.id)))
    assert actions.count("extension.reveal_voicemail_pin") == 5
    assert "extension.regenerate_voicemail_pin" in actions


def test_voicemail_pin_operator_forbidden(client):
    as_user(client, "admin")
    create(client, voicemail=True)
    client.post("/api/auth/logout")
    as_user(client, "oper")
    assert client.get("/api/extensions/1010/voicemail-pin").status_code == 403
    assert client.post("/api/extensions/1010/regenerate-voicemail-pin").status_code == 403
    assert client.get("/api/extensions/1010").json()["voicemail"] is True


def test_voicemail_pin_from_phone(admin, settings, tmp_path):
    from rpbx.crypto import SecretBox
    from rpbx.voicemail import import_pins

    create(admin, voicemail=True)
    create(admin, "1011")
    (tmp_path / "vmpin-1010.txt").write_text("5718\n")
    (tmp_path / "vmpin-1011.txt").write_text("5718\n")  # no voicemail: ignored
    (tmp_path / "vmpin-9999.txt").write_text("5718\n")  # no such extension
    (tmp_path / "vmpin-1012.txt").write_text("12\n")  # not a PIN
    (tmp_path / "vmpin-1013.txt").write_text("1111\n")  # too easy
    (tmp_path / "7-1-2.ok.wav").write_bytes(b"x")  # a phone recording: not touched here

    async def run():
        engine = make_engine(TEST_DATABASE_URL)
        changes = []
        try:
            n = await import_pins(
                make_sessionmaker(engine),
                tmp_path,
                SecretBox(settings.secret_key),
                lambda: changes.append(1),
            )
        finally:
            await engine.dispose()
        return n, len(changes)

    assert asyncio.run(run()) == (1, 1)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["7-1-2.ok.wav"]
    assert admin.get("/api/extensions/1010/voicemail-pin").json()["pin"] == "5718"
    actions = asyncio.run(_query(select(AuditLog.action).order_by(AuditLog.id)))
    assert "extension.voicemail_pin_phone" in actions

"""Trunks API and CLI against real PostgreSQL + Redis."""

import asyncio
import io
import json

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from rpbx import cli
from rpbx.auth.passwords import hash_password
from rpbx.db import make_engine, make_sessionmaker
from rpbx.db.migrate import upgrade
from rpbx.main import create_app
from rpbx.models import AuditLog, Role, Trunk, User

from .conftest import TEST_DATABASE_URL, TEST_REDIS_URL

pytestmark = pytest.mark.integration

PW = "s3cret-password-123"
PROVIDER_PW = "Prov!der#Pass-1"


async def _reset() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE audit_log, users, extensions, trunks, outbound_routes, app_settings, inbound_routes,"
                " menus, sounds, schedules, ring_groups, call_queues, phones, music"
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


def login(client, username):
    resp = client.post("/api/auth/login", json={"username": username, "password": PW})
    assert resp.status_code == 200
    return client


REG = {
    "name": "prov1",
    "label": "Main provider",
    "type": "registration",
    "host": "sip.example.net",
    "username": "2100",
    "password": PROVIDER_PW,
}


def test_create_registration_trunk_password_encrypted(client):
    admin = login(client, "admin")
    resp = admin.post("/api/trunks", json=REG)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "prov1" and body["type"] == "registration"
    assert body["has_password"] is True and "password" not in body
    assert body["codecs"] == ["alaw", "ulaw"] and body["port"] == 5060
    (stored,) = asyncio.run(_query(select(Trunk.secret_enc)))
    assert PROVIDER_PW not in stored
    actions = asyncio.run(_query(select(AuditLog.action)))
    assert "trunk.create" in actions


def test_create_ip_trunk_without_credentials(client):
    admin = login(client, "admin")
    resp = admin.post(
        "/api/trunks",
        json={"name": "carrier", "label": "Carrier", "type": "ip", "host": "203.0.113.10"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["has_password"] is False


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"name": "1bad"}, "trunk.invalid_name"),
        ({"host": "sip example"}, "trunk.invalid_host"),
        ({"password": "has space"}, "trunk.invalid_password"),
        ({"username": None}, "trunk.missing_credentials"),
        ({"password": None}, "trunk.missing_credentials"),
        ({"codecs": ["speex"]}, "trunk.invalid_codecs"),
        ({"label": 'a"b'}, "trunk.invalid_label"),
        ({"max_channels": 0}, "trunk.invalid_max_channels"),
    ],
)
def test_create_validation(client, change, code):
    admin = login(client, "admin")
    resp = admin.post("/api/trunks", json={**REG, **change})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == code


def test_duplicate(client):
    admin = login(client, "admin")
    admin.post("/api/trunks", json=REG)
    resp = admin.post("/api/trunks", json=REG)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "trunk.exists"


def test_update_and_password_change(client):
    admin = login(client, "admin")
    admin.post("/api/trunks", json=REG)
    resp = admin.patch(
        "/api/trunks/prov1",
        json={"label": "Backup", "port": 5080, "max_channels": 4, "enabled": False},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["label"], body["port"], body["max_channels"], body["enabled"]) == (
        "Backup",
        5080,
        4,
        False,
    )
    # A registration trunk cannot lose its password ...
    resp = admin.patch("/api/trunks/prov1", json={"password": ""})
    assert resp.json()["error"]["code"] == "trunk.missing_credentials"
    # ... but it can once it becomes an IP trunk.
    resp = admin.patch("/api/trunks/prov1", json={"type": "ip", "password": ""})
    assert resp.status_code == 200 and resp.json()["has_password"] is False

    admin.patch("/api/trunks/prov1", json={"password": "New-Pass-99"})
    assert admin.get("/api/trunks/prov1/secret").json()["password"] == "New-Pass-99"


def test_reveal_is_audited_and_admin_only(client):
    admin = login(client, "admin")
    admin.post("/api/trunks", json=REG)
    resp = admin.get("/api/trunks/prov1/secret")
    assert resp.json() == {"name": "prov1", "password": PROVIDER_PW}
    actions = asyncio.run(_query(select(AuditLog.action)))
    assert "trunk.reveal_secret" in actions

    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    listing = oper.get("/api/trunks")
    assert listing.status_code == 200
    assert listing.json()[0]["name"] == "prov1"
    assert PROVIDER_PW not in listing.text
    assert oper.get("/api/trunks/prov1/secret").status_code == 403
    assert oper.post("/api/trunks", json={**REG, "name": "prov2"}).status_code == 403
    assert oper.patch("/api/trunks/prov1", json={"label": "x"}).status_code == 403
    assert oper.delete("/api/trunks/prov1").status_code == 403


def test_delete_and_not_found(client):
    admin = login(client, "admin")
    admin.post("/api/trunks", json=REG)
    assert admin.delete("/api/trunks/prov1").status_code == 204
    resp = admin.get("/api/trunks/prov1")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "trunk.not_found"


def test_anonymous_is_rejected(client):
    assert client.get("/api/trunks").status_code == 401


def test_cli_create_and_list(settings, monkeypatch):
    args = cli.build_parser().parse_args(
        [
            "create-trunk",
            "prov9",
            "--type",
            "registration",
            "--host",
            "sip.example.net",
            "--username",
            "2100",
            "--password-stdin",
        ]
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(PROVIDER_PW + "\n"))
    out = asyncio.run(cli.run(args, settings))
    assert "created registration trunk prov9" in out
    listing = asyncio.run(cli.run(cli.build_parser().parse_args(["list-trunks"]), settings))
    assert "prov9" in listing and "sip.example.net:5060" in listing

    missing = cli.build_parser().parse_args(
        ["create-trunk", "prov8", "--type", "registration", "--host", "sip.example.net"]
    )
    with pytest.raises(cli.CliError):
        asyncio.run(cli.run(missing, settings))


def test_cli_firewall_sources(settings, monkeypatch):
    async def fake_resolve(host):
        if host == "gone.example.net":
            raise OSError("no such host")
        return {"sip.example.net": ["198.51.100.20"], "203.0.113.9": ["203.0.113.9"]}.get(host, [])

    monkeypatch.setattr(cli, "resolve_ipv4", fake_resolve)
    args = ["create-trunk", "ta", "--type", "ip", "--host", "203.0.113.9"]
    monkeypatch.setattr(cli, "_apply_asterisk", _no_apply)
    asyncio.run(cli.run(cli.build_parser().parse_args(args), settings))
    args = ["create-trunk", "tb", "--type", "ip", "--host", "sip.example.net"]
    asyncio.run(cli.run(cli.build_parser().parse_args(args), settings))
    # A name that does not resolve is left out; the others are still printed.
    args = ["create-trunk", "tc", "--type", "ip", "--host", "gone.example.net"]
    asyncio.run(cli.run(cli.build_parser().parse_args(args), settings))
    out = asyncio.run(cli.run(cli.build_parser().parse_args(["firewall-sources"]), settings))
    assert out.splitlines() == ["198.51.100.20", "203.0.113.9"]


async def _no_apply(*_args):
    return "apply skipped"


def test_cli_firewall_sources_keeps_last_known_address(settings, monkeypatch):
    dns = {"sip.example.net": ["198.51.100.20"], "other.example.net": ["198.51.100.30"]}

    async def resolve(host):
        if host not in dns:
            raise OSError("DNS down")
        return dns[host]

    def sources():
        args = cli.build_parser().parse_args(["firewall-sources"])
        return asyncio.run(cli.run(args, settings)).splitlines()

    monkeypatch.setattr(cli, "_apply_asterisk", _no_apply)
    monkeypatch.setattr(cli, "resolve_ipv4", resolve)
    for name, host in (("td", "sip.example.net"), ("te", "other.example.net")):
        args = ["create-trunk", name, "--type", "ip", "--host", host]
        asyncio.run(cli.run(cli.build_parser().parse_args(args), settings))
    assert sources() == ["198.51.100.20", "198.51.100.30"]

    # DNS for one provider fails: its last known address stays allowed.
    del dns["sip.example.net"]
    assert sources() == ["198.51.100.20", "198.51.100.30"]

    # A provider that is removed drops out at once, even while another one fails to resolve.
    asyncio.run(_delete_trunk("te"))
    assert sources() == ["198.51.100.20"]


async def _delete_trunk(name):
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM trunks WHERE name = :n"), {"n": name})
    await engine.dispose()


def test_cli_health(settings, monkeypatch):
    """What the updater (deploy/update) compares before and after an update."""

    class Ari:
        def __init__(self, *_args):
            pass

        async def endpoint_configured(self, number):
            return number != "1002"

    class Ami(Ari):
        async def pjsip_registrations(self):
            return [
                {"ObjectName": "trunk-ta", "Status": "Registered"},
                {"ObjectName": "trunk-tb", "Status": "Rejected"},
            ]

    def health():
        args = cli.build_parser().parse_args(["health"])
        return json.loads(asyncio.run(cli.run(args, settings)))

    monkeypatch.setattr(cli, "_apply_asterisk", _no_apply)
    for number in ("1001", "1002"):
        args = ["create-extension", number, "--name", "Lab"]
        asyncio.run(cli.run(cli.build_parser().parse_args(args), settings))
    monkeypatch.setattr(cli, "AriClient", Ari)
    monkeypatch.setattr(cli, "AmiClient", Ami)
    report = health()
    assert report["error"] is None
    assert (report["missing"], report["registered"]) == (["1002"], ["trunk-ta"])

    async def down(self):
        raise cli.AmiError("no connection")

    monkeypatch.setattr(Ami, "pjsip_registrations", down)
    assert "no connection" in health()["error"]

import asyncio

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from rpbx.auth.passwords import hash_password
from rpbx.db import make_engine, make_sessionmaker
from rpbx.db.migrate import upgrade
from rpbx.main import create_app
from rpbx.models import AuditLog, Role, User

from .conftest import TEST_DATABASE_URL, TEST_REDIS_URL

pytestmark = pytest.mark.integration

PW = "s3cret-password-123"
GOOD = "number,display_name,password,enabled\n1001,Reception,,true\n1002,پذیرش,Abcdefgh12345678,false\n"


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


async def _actions():
    engine = make_engine(TEST_DATABASE_URL)
    async with make_sessionmaker(engine)() as db:
        rows = (await db.scalars(select(AuditLog.action).order_by(AuditLog.id))).all()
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


def login(client, username="admin"):
    assert (
        client.post("/api/auth/login", json={"username": username, "password": PW}).status_code
        == 200
    )
    return client


def upload(client, body: str, dry_run: bool):
    return client.post(
        "/api/extensions/import",
        params={"dry_run": str(dry_run).lower()},
        files={"file": ("ext.csv", body.encode("utf-8"), "text/csv")},
    )


def test_template_download(client):
    login(client)
    resp = client.get("/api/extensions/import/template")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]


def test_dry_run_saves_nothing(client):
    login(client)
    report = upload(client, GOOD, dry_run=True).json()
    assert report == {"dry_run": True, "total_rows": 2, "valid_rows": 2, "created": 0, "errors": []}
    assert client.get("/api/extensions").json()["total"] == 0


def test_import_then_export(client):
    login(client)
    report = upload(client, GOOD, dry_run=False).json()
    assert report["created"] == 2
    page = client.get("/api/extensions").json()
    assert [(e["number"], e["enabled"]) for e in page["items"]] == [("1001", True), ("1002", False)]
    assert client.get("/api/extensions/1002/secret").json()["password"] == "Abcdefgh12345678"

    plain = client.get("/api/extensions/export").content.decode("utf-8-sig")
    assert "1002,پذیرش,,false" in plain
    with_secrets = client.get("/api/extensions/export", params={"include_secrets": "true"})
    assert "Abcdefgh12345678" in with_secrets.content.decode("utf-8-sig")
    assert "extension.export_secrets" in asyncio.run(_actions())
    assert "extension.import" in asyncio.run(_actions())


def test_departments_keep_one_spelling(client):
    login(client)
    head = "number,display_name,department\n"
    upload(client, head + "1001,A,Sales\n", dry_run=False)
    upload(client, head + "1002,B,SALES\n1003,C,Front desk\n1004,D,front  Desk\n", dry_run=False)
    assert client.get("/api/extensions/departments").json() == ["Front desk", "Sales"]
    plain = client.get("/api/extensions/export").content.decode("utf-8-sig")
    assert "1002,B,,true,default,Sales" in plain and "1004,D,,true,default,Front desk" in plain


def test_one_bad_row_saves_nothing(client):
    login(client)
    body = GOOD + '1003,Bad"Name,,\n'
    dry = upload(client, body, dry_run=True)
    assert dry.status_code == 200
    assert dry.json()["errors"] == [
        {
            "row": 3,
            "field": "display_name",
            "code": "extension.invalid_name",
            "message": dry.json()["errors"][0]["message"],
        }
    ]
    real = upload(client, body, dry_run=False)
    assert real.status_code == 422
    assert real.json()["created"] == 0
    assert client.get("/api/extensions").json()["total"] == 0


def test_existing_numbers_are_errors(client):
    login(client)
    client.post("/api/extensions", json={"number": "1001", "display_name": "Old"})
    report = upload(client, GOOD, dry_run=True).json()
    assert [(e["row"], e["code"]) for e in report["errors"]] == [(1, "extension.exists")]
    assert report["valid_rows"] == 1


def test_operator_cannot_import_or_export_secrets(client):
    login(client, "oper")
    assert upload(client, GOOD, dry_run=True).status_code == 403
    assert client.get("/api/extensions/export").status_code == 200
    assert (
        client.get("/api/extensions/export", params={"include_secrets": "true"}).status_code == 403
    )
    assert client.get("/api/extensions/import/template").status_code == 200


def test_call_waiting_survives_export_and_import(client):
    login(client)
    body = "number,display_name,call_waiting\n1001,Reception,off\n1002,Sales,\n"
    assert upload(client, body, dry_run=False).json()["created"] == 2
    exported = client.get("/api/extensions/export").content.decode("utf-8-sig")
    assert "1001,Reception,,true,off" in exported and "1002,Sales,,true,default" in exported
    for number in ("1001", "1002"):
        assert client.delete(f"/api/extensions/{number}").status_code == 204
    assert upload(client, exported, dry_run=False).json()["created"] == 2
    assert client.get("/api/extensions/1001").json()["call_waiting"] == "off"

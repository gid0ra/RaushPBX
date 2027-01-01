"""Login, logout, sessions, roles, rate limit and CLI against real PostgreSQL + Redis."""

import argparse
import asyncio

import pytest
import redis.asyncio as aioredis
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from rpbx.auth.deps import require
from rpbx.auth.passwords import hash_password
from rpbx.cli import CliError, run
from rpbx.db import make_engine, make_sessionmaker
from rpbx.db.migrate import upgrade
from rpbx.main import create_app
from rpbx.models import AuditLog, Role, User

from .conftest import TEST_DATABASE_URL, TEST_REDIS_URL

pytestmark = pytest.mark.integration

PW = "s3cret-password-123"


async def _reset() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE audit_log, users RESTART IDENTITY CASCADE"))
    await engine.dispose()
    r = aioredis.from_url(TEST_REDIS_URL)
    await r.flushdb()
    await r.aclose()


async def _add_user(username: str, role: Role, active: bool = True) -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with make_sessionmaker(engine)() as db:
        db.add(
            User(username=username, password_hash=hash_password(PW), role=role, is_active=active)
        )
        await db.commit()
    await engine.dispose()


async def _audit_actions() -> list[str]:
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
    asyncio.run(_add_user("admin", Role.admin))
    asyncio.run(_add_user("oper", Role.operator))
    asyncio.run(_add_user("gone", Role.admin, active=False))


@pytest.fixture
def client(settings):
    app = create_app(settings)

    @app.get("/api/_test/viewer")
    async def viewer(user=Depends(require("dashboard.view"))):  # noqa: B008
        return {"user": user.username}

    @app.post("/api/_test/admin")
    async def admin_only(user=Depends(require("system.settings"))):  # noqa: B008
        return {"user": user.username}

    with TestClient(app) as c:
        yield c


def login(client, username="admin", password=PW):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_login_sets_httponly_cookie_and_me_works(client):
    resp = login(client)
    assert resp.status_code == 200, resp.text
    assert resp.json()["role"] == "admin"
    cookie = resp.headers["set-cookie"]
    assert "rpbx_session=" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "admin"
    assert "system.settings" in me.json()["permissions"]
    assert me.json()["last_login_at"] is not None
    assert me.json()["timezone"] == resp.json()["timezone"] == "Asia/Tehran"


def test_username_is_case_insensitive(client):
    assert login(client, "ADMIN").status_code == 200


@pytest.mark.parametrize(
    ("username", "password"), [("admin", "wrong"), ("nobody", PW), ("gone", PW)]
)
def test_bad_credentials_rejected(client, username, password):
    resp = login(client, username, password)
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "auth.invalid_credentials"
    assert client.get("/api/auth/me").status_code == 401


def test_me_requires_login(client):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "auth.not_authenticated"


def test_logout_revokes_session(client):
    login(client)
    token = client.cookies.get("rpbx_session")
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set("rpbx_session", token)  # replaying the old cookie must not work
    assert client.get("/api/auth/me").status_code == 401


def test_lockout_after_five_failures(client, settings):
    for _ in range(settings.login_max_failures):
        assert login(client, password="wrong").status_code == 401
    resp = login(client)  # even the right password is refused while locked
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "auth.too_many_attempts"
    assert int(resp.headers["retry-after"]) > 0


def test_success_resets_failure_counter(client, settings):
    for _ in range(settings.login_max_failures - 1):
        login(client, password="wrong")
    assert login(client).status_code == 200
    for _ in range(settings.login_max_failures - 1):
        login(client, password="wrong")
    assert login(client).status_code == 200


def test_operator_is_read_only(client):
    login(client, "oper")
    assert client.get("/api/_test/viewer").status_code == 200
    resp = client.post("/api/_test/admin")
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "auth.forbidden"


def test_admin_can_write(client):
    login(client)
    assert client.post("/api/_test/admin").status_code == 200


def test_audit_entries(client):
    login(client, password="wrong")
    login(client)
    client.post("/api/auth/logout")
    assert asyncio.run(_audit_actions()) == ["auth.login_failed", "auth.login", "auth.logout"]


def _cli(settings, *argv):
    from rpbx.cli import build_parser

    args: argparse.Namespace = build_parser().parse_args(list(argv))
    return asyncio.run(run(args, settings))


def test_cli_create_user_then_login(client, settings):
    out = _cli(settings, "create-user", "ali", "--role", "operator")
    password = out.split("password: ")[1].strip()
    assert len(password) == 24
    assert login(client, "ali", password).status_code == 200
    with pytest.raises(CliError):
        _cli(settings, "create-user", "ali", "--role", "admin")


def test_cli_disable_kills_sessions(client, settings):
    login(client, "oper")
    assert client.get("/api/auth/me").status_code == 200
    _cli(settings, "disable", "oper")
    assert client.get("/api/auth/me").status_code == 401
    assert login(client, "oper").status_code == 401


def test_cli_set_role_kills_sessions(client, settings):
    login(client, "oper")
    _cli(settings, "set-role", "oper", "--role", "admin")
    assert client.get("/api/auth/me").status_code == 401
    login(client, "oper")
    assert client.post("/api/_test/admin").status_code == 200


def test_parallel_attempts_cannot_exceed_limit(settings):
    from concurrent.futures import ThreadPoolExecutor

    from rpbx.auth import ratelimit

    async def burst() -> list[int]:
        r = aioredis.from_url(TEST_REDIS_URL, decode_responses=True)
        try:
            return list(
                await asyncio.gather(
                    *(ratelimit.reserve_attempt(r, "admin", "10.0.0.1", 5, 900) for _ in range(20))
                )
            )
        finally:
            await r.aclose()

    with ThreadPoolExecutor(1) as ex:
        results = ex.submit(asyncio.run, burst()).result()
    assert sum(1 for w in results if w == 0) == settings.login_max_failures

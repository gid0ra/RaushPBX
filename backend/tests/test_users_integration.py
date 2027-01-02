"""Users of the panel: who may do what to whom, and where the passwords go."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from rpbx.auth.sessions import COOKIE_NAME
from rpbx.db import make_engine, make_sessionmaker
from rpbx.db.migrate import upgrade
from rpbx.main import create_app
from rpbx.models import AuditLog, PanelRole, Role, User

from .conftest import TEST_DATABASE_URL, TEST_REDIS_URL
from .test_auth_integration import PW, _add_user, _reset, login

pytestmark = pytest.mark.integration
NEW = "Green-Kettle-47-river"


def _db(work):
    async def go():
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            out = await work(db)
            await db.commit()
        await engine.dispose()
        return out

    return asyncio.run(go())


def _audit():
    async def work(db):
        return list(await db.scalars(select(AuditLog).order_by(AuditLog.id)))

    return _db(work)


def _role(key, permissions):
    async def work(db):
        old = await db.scalar(select(PanelRole).where(PanelRole.key == key))
        if old:
            old.permissions = permissions
        else:
            db.add(PanelRole(key=key, name=f"Role {key}", permissions=permissions))

    _db(work)


def _give(name, role):
    async def work(db):
        await db.execute(update(User).where(User.username == name).values(role=role))

    _db(work)


@pytest.fixture
def two(settings):
    upgrade(TEST_DATABASE_URL)
    asyncio.run(_reset())
    asyncio.run(_add_user("admin", Role.admin))
    asyncio.run(_add_user("oper", Role.operator))
    with TestClient(create_app(settings)) as one, TestClient(create_app(settings)) as other:
        assert login(one).status_code == 200
        yield one, other


def _ids(client):
    return {u["username"]: u["id"] for u in client.get("/api/users").json()["users"]}


def _code(answer):
    return answer.status_code, answer.json()["error"]["code"]


def _age_session(seconds):
    """As if the password had been given that long ago."""

    async def go():
        r = aioredis.from_url(TEST_REDIS_URL, decode_responses=True)
        for key in await r.keys("rpbx:sess:*"):
            await r.hincrbyfloat(key, "created", -seconds)
        await r.aclose()

    asyncio.run(go())


def test_list(two):
    one, _ = two
    data = one.get("/api/users").json()
    admin, oper = data["users"]
    assert admin["own"] and not admin["may_change"]
    assert oper["may_change"] and oper["is_active"] and oper["last_login_at"] is None
    assert not admin["must_change_password"] and not oper["must_change_password"]
    assert [r["key"] for r in data["roles"]][:2] == ["admin", "operator"]
    assert "password_hash" not in json.dumps(data)


def test_new_user_first_chooses_a_password(two):
    one, other = two
    made = one.post("/api/users", json={"username": " Reception ", "role": "operator"})
    assert made.status_code == 201 and made.headers["cache-control"] == "no-store"
    password = made.json()["password"]
    assert made.json()["user"]["username"] == "reception"

    first = login(other, "reception", password)
    assert first.status_code == 200 and first.json()["must_change_password"]
    assert other.get("/api/auth/me").status_code == 200
    for path in ("/api/extensions", "/api/names", "/api/users"):
        assert _code(other.get(path)) == (403, "auth.password_change_needed"), path
    assert _code(other.post("/api/auth/confirm", json={"password": password})) == (
        403,
        "auth.password_change_needed",
    )
    same = other.put("/api/auth/password", json={"current": password, "new": password})
    assert _code(same) == (422, "password.same")
    done = other.put("/api/auth/password", json={"current": password, "new": NEW})
    assert done.status_code == 204
    assert not other.get("/api/auth/me").json()["must_change_password"]
    assert other.get("/api/extensions").status_code == 200


@pytest.mark.parametrize(
    ("username", "role", "answer"),
    [
        ("x", "operator", (422, "user.invalid_username")),
        ("a b c", "operator", (422, "user.invalid_username")),
        ("OPER", "operator", (409, "user.exists")),
        ("nora", "nothing", (404, "role.not_found")),
    ],
)
def test_refused_names_and_roles(two, username, role, answer):
    assert _code(two[0].post("/api/users", json={"username": username, "role": role})) == answer


def test_new_password_ends_the_sessions(two):
    one, other = two
    assert login(other, "oper").status_code == 200
    answer = one.post(f"/api/users/{_ids(one)['oper']}/password")
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    assert other.get("/api/auth/me").status_code == 401
    assert login(other, "oper").status_code == 401
    assert login(other, "oper", answer.json()["password"]).json()["must_change_password"]


def test_disable_enable_and_delete(two):
    one, other = two
    user = f"/api/users/{_ids(one)['oper']}"
    assert login(other, "oper").status_code == 200
    assert one.put(f"{user}/active", json={"active": False}).json()["is_active"] is False
    assert other.get("/api/auth/me").status_code == 401
    assert login(other, "oper").status_code == 401
    assert one.put(f"{user}/active", json={"active": True}).json()["is_active"] is True
    assert login(other, "oper").status_code == 200
    assert one.delete(user).status_code == 204
    assert other.get("/api/auth/me").status_code == 401
    assert _code(one.delete(user)) == (404, "user.not_found")
    # The audit log keeps the name, also in what the user did.
    rows = _audit()
    assert rows[-1].action == "user.delete" and rows[-1].target == "oper"
    assert rows[-1].actor == "admin" and rows[-1].details == {"role": "operator"}
    assert any(r.actor == "oper" and r.actor_user_id is None for r in rows)


def test_role_counts_from_the_next_request(two):
    one, other = two
    assert login(other, "oper").status_code == 200
    assert other.get("/api/users").status_code == 403
    url = f"/api/users/{_ids(one)['oper']}/role"
    assert one.put(url, json={"role": "admin"}).json()["role"] == "admin"
    assert other.get("/api/users").status_code == 200
    row = _audit()[-1]
    assert (row.action, row.details) == ("user.set_role", {"from": "operator", "role": "admin"})


def test_nobody_does_it_to_themselves(two):
    one, _ = two
    own = f"/api/users/{_ids(one)['admin']}"
    for answer in (
        one.put(f"{own}/role", json={"role": "operator"}),
        one.put(f"{own}/active", json={"active": False}),
        one.post(f"{own}/password"),
        one.delete(own),
    ):
        assert _code(answer) == (409, "user.own")


def test_nobody_touches_or_makes_somebody_with_more_rights(two):
    _, other = two
    _role("desk", ["users.manage", "queues.view"])
    _role("more", ["queues.view", "trunks.view"])
    _give("oper", "desk")
    assert login(other, "oper").status_code == 200
    data = other.get("/api/users").json()
    assert [r["key"] for r in data["roles"]] == ["desk"]
    admin = data["users"][0]
    assert admin["username"] == "admin" and not admin["may_change"]
    url = f"/api/users/{admin['id']}"
    refused = (403, "role.more_than_own")
    assert _code(other.put(f"{url}/role", json={"role": "desk"})) == refused
    assert _code(other.put(f"{url}/active", json={"active": False})) == refused
    assert _code(other.post(f"{url}/password")) == refused
    assert _code(other.delete(url)) == refused
    for role in ("admin", "more"):
        assert _code(other.post("/api/users", json={"username": "nora", "role": role})) == refused
    made = other.post("/api/users", json={"username": "nora", "role": "desk"})
    assert made.status_code == 201
    nora = f"/api/users/{made.json()['user']['id']}/role"
    assert _code(other.put(nora, json={"role": "more"})) == refused


@pytest.mark.parametrize("_again", range(5))
def test_two_admins_cannot_remove_each_other(two, _again):
    """Both at the same moment: one of them stays."""
    one, other = two
    asyncio.run(_add_user("second", Role.admin))
    assert login(other, "second").status_code == 200
    ids = _ids(one)
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(one.put, f"/api/users/{ids['second']}/active", json={"active": False})
        b = pool.submit(other.put, f"/api/users/{ids['admin']}/active", json={"active": False})
        answers = [a.result().status_code, b.result().status_code]

    async def work(db):
        return list(
            await db.scalars(select(User.username).where(User.role == "admin", User.is_active))
        )

    assert len(_db(work)) == 1, answers
    # The slower one is too late: signed out already, or no admin would be left.
    assert 200 in answers and not set(answers) - {200, 401, 409}, answers


@pytest.mark.parametrize("change", [{"is_active": False}, {"role": "operator"}])
def test_who_loses_the_right_while_waiting_is_too_late(two, change):
    one, other = two
    asyncio.run(_add_user("second", Role.admin))
    assert login(other, "second").status_code == 200

    async def work(db):
        """Holds the lock until the request waits for it, then takes the right away."""
        loop = asyncio.get_running_loop()
        await db.scalar(select(PanelRole).where(PanelRole.key == "admin").with_for_update())
        body = {"username": "nora", "role": "admin"}
        answer = loop.run_in_executor(None, lambda: other.post("/api/users", json=body))
        await asyncio.sleep(1)
        assert not answer.done()
        await db.execute(update(User).where(User.username == "second").values(**change))
        await db.commit()
        return await answer

    assert _db(work).status_code in (401, 403)
    assert "nora" not in _ids(one)


def test_dangerous_changes_need_the_password_again(two):
    one, _ = two
    url = f"/api/users/{_ids(one)['oper']}"
    _role("desk", ["queues.view"])
    _age_session(11 * 60)
    dangerous = [
        lambda: one.post("/api/users", json={"username": "nora", "role": "operator"}),
        lambda: one.put(f"{url}/role", json={"role": "admin"}),
        lambda: one.post(f"{url}/password"),
        lambda: one.put("/api/roles/desk", json={"name": "Desk", "permissions": ["hours.view"]}),
        lambda: one.put(f"{url}/active", json={"active": True}),
        lambda: one.delete(url),
    ]
    for change in dangerous:
        assert _code(change()) == (403, "auth.confirm_password")
    assert one.put(f"{url}/active", json={"active": False}).status_code == 200
    wrong = one.post("/api/auth/confirm", json={"password": "wrong-password-1"})
    assert _code(wrong) == (422, "auth.wrong_password")
    assert _audit()[-1].action == "auth.confirm_failed"
    assert _code(dangerous[1]()) == (403, "auth.confirm_password")
    assert one.post("/api/auth/confirm", json={"password": PW}).status_code == 204
    for change in dangerous:
        assert change().status_code < 300


def test_guesses_at_the_confirmation_are_stopped(two, settings):
    one, _ = two
    for _n in range(settings.login_max_failures):
        assert one.post("/api/auth/confirm", json={"password": "no"}).status_code == 422
    assert _code(one.post("/api/auth/confirm", json={"password": PW})) == (
        429,
        "auth.too_many_attempts",
    )


def test_confirming_does_not_bring_an_ended_session_back(two):
    one, _ = two
    token = one.cookies[COOKIE_NAME]
    assert one.post("/api/auth/logout").status_code == 204
    one.cookies.set(COOKIE_NAME, token)
    assert one.post("/api/auth/confirm", json={"password": PW}).status_code == 401

    async def keys():
        r = aioredis.from_url(TEST_REDIS_URL)
        found = await r.keys("rpbx:sess:*")
        await r.aclose()
        return found

    assert asyncio.run(keys()) == []


def test_no_password_in_logs_or_errors(two, caplog):
    one, other = two
    caplog.set_level(logging.DEBUG)
    made = one.post("/api/users", json={"username": "nora", "role": "operator"}).json()
    again = one.post(f"/api/users/{made['user']['id']}/password").json()
    login(other, "nora", again["password"])
    secret = [made["password"], again["password"], PW, "my-typo-password", NEW]
    errors = [
        one.post("/api/auth/confirm", json={"password": "my-typo-password"}),
        other.put("/api/auth/password", json={"current": "my-typo-password", "new": NEW}),
    ]
    one.post("/api/auth/confirm", json={"password": PW})
    other.put("/api/auth/password", json={"current": again["password"], "new": NEW})
    text = caplog.text + "".join(e.text for e in errors)
    text += json.dumps([[r.action, r.target, r.actor, r.details] for r in _audit()])
    assert "user.set_password" in text
    for password in secret:
        assert password not in text

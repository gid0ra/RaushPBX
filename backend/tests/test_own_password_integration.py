"""A user changes their own password in the panel."""

import asyncio
import json
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.api import auth as auth_api
from rpbx.auth.passwords import check_new_password, hash_password
from rpbx.auth.sessions import COOKIE_NAME
from rpbx.db import make_engine, make_sessionmaker
from rpbx.db.migrate import upgrade
from rpbx.errors import AppError
from rpbx.main import create_app
from rpbx.models import AuditLog, Role, User

from .conftest import TEST_DATABASE_URL
from .test_auth_integration import PW, _add_user, _reset, login

NEW = "Green-Kettle-47-river"
URL = "/api/auth/password"


@pytest.mark.parametrize(
    ("password", "code"),
    [
        ("short-pass1", "too_short"),
        ("x1Y-" * 65, "too_long"),
        ("Reception.Desk", "is_username"),
        ("reception.desk2027!", "is_username"),
        ("Password2027!!", "common"),
        ("aaaaaaaaaaaaaa", "common"),
        ("123456789012", "common"),
        ("qwertyuiopas", "common"),
        (PW, "same"),
    ],
)
def test_rule(password, code):
    with pytest.raises(AppError) as error:
        check_new_password(password, "reception.desk", hash_password(PW))
    assert error.value.code == f"password.{code}" and password not in error.value.message


def test_rule_lets_good_ones_pass():
    for password in (NEW, "correct horse in the garden", "یک رمز فارسی بلند"):
        check_new_password(password, "ali", hash_password(PW))


@pytest.fixture
def two(settings):
    upgrade(TEST_DATABASE_URL)
    asyncio.run(_reset())
    asyncio.run(_add_user("admin", Role.admin))
    asyncio.run(_add_user("oper", Role.operator))
    with TestClient(create_app(settings)) as one, TestClient(create_app(settings)) as other:
        yield one, other


def _change(client, current=PW, new=NEW, **more):
    return client.put(URL, json={"current": current, "new": new, **more})


def _code(answer):
    return answer.status_code, answer.json()["error"]["code"]


def _rows(table):
    async def go():
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            rows = list(await db.scalars(select(table).order_by(table.id)))
        await engine.dispose()
        return rows

    return asyncio.run(go())


@pytest.mark.integration
@pytest.mark.parametrize("name", ["admin", "oper"])
def test_other_browsers_end_and_this_one_goes_on(two, name):
    one, other = two
    assert login(one, name).status_code == login(other, name).status_code == 200
    old = one.cookies[COOKIE_NAME]
    assert _change(one).status_code == 204
    assert one.cookies[COOKIE_NAME] != old
    assert one.get("/api/auth/me").json()["username"] == name
    assert other.get("/api/auth/me").status_code == 401
    other.cookies.clear()
    assert other.get("/api/auth/me", headers={"Cookie": f"{COOKIE_NAME}={old}"}).status_code == 401
    assert login(other, name).status_code == 401
    answer = other.post("/api/auth/login", json={"username": name, "password": NEW})
    assert answer.status_code == 200


@pytest.mark.integration
def test_only_ones_own(two):
    one, other = two
    assert _change(one).status_code == 401
    login(one, "oper")
    login(other, "admin")
    before = {u.username: u.password_hash for u in _rows(User)}
    assert _change(one, username="admin", id=1, user_id=1).status_code == 204
    after = {u.username: u.password_hash for u in _rows(User)}
    assert after["admin"] == before["admin"] and after["oper"] != before["oper"]
    assert other.get("/api/auth/me").status_code == 200


@pytest.mark.integration
def test_wrong_ones_are_counted_like_logins(two, settings):
    one, other = two
    login(one, "oper")
    for _ in range(settings.login_max_failures):
        assert _code(_change(one, current="not-my-password")) == (422, "auth.wrong_password")
    blocked = _change(one)
    assert _code(blocked) == (429, "auth.too_many_attempts") and blocked.headers["Retry-After"]
    assert login(other, "oper").status_code == 429
    assert one.get("/api/auth/me").status_code == 200  # the session is still good


@pytest.mark.integration
def test_no_password_in_answers_logs_and_audit(two, caplog):
    one, _ = two
    caplog.set_level(logging.DEBUG)
    login(one, "oper")
    wrong, weak, long = "Wrong-Secret-991", "Password2027!!", "Long-Secret-77" * 30
    answers = [_change(one, current=wrong), _change(one, new=weak), _change(one, current=long),
               _change(one, new=long), _change(one)]  # fmt: skip
    assert [a.status_code for a in answers] == [422] * 4 + [204]
    rows = [r for r in _rows(AuditLog) if "password" in r.action]
    assert [(r.action, r.actor, (r.details or {}).get("reason")) for r in rows] == [
        ("auth.password_change_refused", "oper", "auth.wrong_password"),
        ("auth.password_change_refused", "oper", "password.common"),
        ("auth.password_change_refused", "oper", "auth.wrong_password"),
        ("auth.password_change_refused", "oper", "password.too_long"),
        ("auth.password_changed", "oper", None),
    ]
    assert all(r.ip for r in rows)
    seen = caplog.text + "".join(a.text for a in answers) + json.dumps([r.details for r in rows])
    for secret in (wrong, weak, long, PW, NEW):
        assert secret not in seen


@pytest.mark.integration
def test_a_login_with_the_old_password_at_the_same_moment(two, monkeypatch):
    """The password is changed after the login has checked it, and before its session is there."""
    one, other = two
    login(one, "oper")
    start, changed = auth_api._start_session, []

    async def slow(request, response, user_id):
        if not changed:
            changed.append(True)
            changed.append(await asyncio.to_thread(lambda: _change(one).status_code))
        return await start(request, response, user_id)

    monkeypatch.setattr(auth_api, "_start_session", slow)
    answer = login(other, "oper")
    assert changed == [True, 204] and answer.status_code == 401
    assert COOKIE_NAME not in other.cookies
    assert one.get("/api/auth/me").status_code == 200

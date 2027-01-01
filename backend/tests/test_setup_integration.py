"""The setup wizard: one-time code, everything set in one step, closed for good afterwards."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from rpbx import cli, ready_music
from rpbx.db import make_engine
from rpbx.main import create_app
from tests.conftest import TEST_DATABASE_URL
from tests.test_auth_integration import PW, _reset, _schema, login  # noqa: F401
from tests.test_host_integration import host  # noqa: F401

pytestmark = pytest.mark.integration

LAN = "192.0.2.0/24"
VIA_NGINX = {"X-Real-IP": "192.0.2.7"}


def sql(statement):
    async def run():
        engine = make_engine(TEST_DATABASE_URL)
        async with engine.begin() as conn:
            result = await conn.execute(text(statement))
            rows = result.all() if result.returns_rows else []
        await engine.dispose()
        return rows

    return asyncio.run(run())


@pytest.fixture(autouse=True)
def _new_device():
    asyncio.run(_reset())
    sql("DELETE FROM app_settings")
    yield
    sql("DELETE FROM app_settings")


@pytest.fixture
def client(settings):
    settings.lan_cidr = LAN
    with TestClient(create_app(settings), client=("127.0.0.1", 5000), headers=VIA_NGINX) as c:
        yield c


def admin_cli(settings, *argv):
    return asyncio.run(cli.run(cli.build_parser().parse_args(argv), settings))


def body(code, **changes):
    return {
        "code": code,
        "language": "fa",
        "username": "Nora",
        "password": PW,
        "phone": ["192.0.2.0/24", "198.51.100.0/24"],
        "management": [LAN],
        "timezone": "Asia/Tehran",
    } | changes


def error(response):
    return response.status_code, response.json()["error"]["code"]


def test_whole_setup(client, settings):
    assert client.get("/api/setup").json() == {
        "needed": True, "language": None, "restoring": False, "restore_error": None
    }  # fmt: skip
    code = admin_cli(settings, "setup-code")
    assert admin_cli(settings, "setup-code") == code  # shown again, not changed
    stored = sql("SELECT value FROM app_settings WHERE key = 'setup.code'")[0][0]
    assert code.replace("-", "") not in str(stored)
    found = client.post("/api/setup/check", json={"code": code.lower()}).json()
    assert found == {
        "phone": [LAN],
        "management": [LAN],
        "your_address": "192.0.2.7",
        "can_check_updates": False,
    }
    r = client.post("/api/setup", json=body(code))
    assert r.status_code == 204, r.text
    assert client.get("/api/setup").json() == {
        "needed": False, "language": "fa", "restoring": False, "restore_error": None
    }  # fmt: skip
    me = login(client, "nora")
    assert me.status_code == 200 and me.json()["role"] == "admin"
    nets = client.get("/api/settings/networks").json()
    assert nets["phone"] == ["192.0.2.0/24", "198.51.100.0/24"] and nets["pending"] is None
    calls = client.get("/api/settings/calls").json()
    assert calls["timezone"] == "Asia/Tehran"
    assert calls["call_messages"] is True  # only in new installations
    details = sql("SELECT details::text FROM audit_log WHERE action = 'setup.finished'")
    assert len(details) == 1 and PW not in details[0][0] and code not in details[0][0]

    # Closed for good, also when its admin is demoted or disabled.
    admin_cli(settings, "create-user", "second", "--role", "admin")
    for change in (["set-role", "nora", "--role", "operator"], ["disable", "nora"]):
        admin_cli(settings, *change)
        assert client.get("/api/setup").json()["needed"] is False
        assert error(client.post("/api/setup", json=body(code))) == (409, "setup.done")
        assert error(client.post("/api/setup/check", json={"code": code})) == (409, "setup.done")
        with pytest.raises(cli.CliError):
            admin_cli(settings, "setup-code")


@pytest.mark.parametrize("has_audio", [True, False])
def test_first_music(client, settings, tmp_path, monkeypatch, has_audio):
    """A new installation begins with the handpan, when this image has it."""
    tune = ready_music.Tune("handpan", {"en": "Handpan"}, tmp_path / "x.wav", "a" * 32, 1000)
    monkeypatch.setattr(ready_music, "installed", lambda _: (tune,) if has_audio else ())
    sql("INSERT INTO music (name, ready) VALUES ('Handpan', 'handpan') ON CONFLICT DO NOTHING")
    music_id = sql("SELECT id FROM music WHERE ready = 'handpan'")[0][0]
    code = admin_cli(settings, "setup-code")
    assert client.post("/api/setup", json=body(code)).status_code == 204
    stored = dict(sql("SELECT key, value FROM app_settings WHERE key LIKE 'music.%'"))
    both = {"music.hold": music_id, "music.new_queue": music_id}
    assert stored == (both if has_audio else {})


def test_nothing_without_the_code(client, settings):
    # Not even with a guess before the code was ever shown.
    assert error(client.post("/api/setup", json=body("AAAA-AAAA"))) == (403, "setup.wrong_code")
    code = admin_cli(settings, "setup-code")
    assert error(client.post("/api/setup", json=body("AAAA-AAAA"))) == (403, "setup.wrong_code")
    assert sql("SELECT count(*) FROM users")[0][0] == 0
    assert sql("SELECT key FROM app_settings") == [("setup.code",)]
    for _ in range(settings.login_max_failures - 2):
        assert client.post("/api/setup/check", json={"code": "wrong"}).status_code == 403
    # Now even the right code has to wait, from this address.
    r = client.post("/api/setup", json=body(code))
    assert error(r) == (429, "auth.too_many_attempts") and int(r.headers["Retry-After"]) > 0
    other = client.post("/api/setup/check", json={"code": code}, headers={"X-Real-IP": "192.0.2.8"})
    assert other.status_code == 200


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"username": "a b"}, (422, "setup.invalid_username")),
        ({"password": "short"}, (422, "setup.password_too_short")),
        ({"phone": []}, (422, "network.empty")),
        ({"management": ["x"]}, (422, "network.invalid_subnet")),
        ({"management": ["198.51.100.0/24"]}, (409, "network.would_lock_out")),
        ({"timezone": "Mars/Base"}, (422, "settings.invalid_timezone")),
    ],
)
def test_wrong_values_change_nothing(client, settings, change, expected):
    code = admin_cli(settings, "setup-code")
    assert error(client.post("/api/setup", json=body(code, **change))) == expected
    assert client.get("/api/setup").json()["needed"] is True
    assert client.post("/api/setup", json=body(code)).status_code == 204


def test_other_networks_cannot_even_ask(client):
    r = client.get("/api/setup", headers={"X-Real-IP": "203.0.113.5"})
    assert error(r) == (403, "network.address_not_allowed")


def test_existing_installation_never_sees_it(client, settings):
    admin_cli(settings, "create-user", "first", "--role", "operator")
    assert client.get("/api/setup").json()["needed"] is False


@pytest.mark.parametrize("answer", [True, False, None])
def test_daily_look_for_releases_is_asked(host, client, settings, answer):  # noqa: F811
    replies, seen = host
    code = admin_cli(settings, "setup-code")
    check = lambda: client.post("/api/setup/check", json={"code": code}).json()  # noqa: E731
    assert check()["can_check_updates"] is False  # an older host service
    replies["hello"]["result"]["commands"].append("update.auto")
    status = {"unavailable": "no_keys", "requested": False, "status": {}, "auto_check": None}
    replies["update.status"] = {"ok": True, "result": status}
    assert check()["can_check_updates"] is False
    status["unavailable"] = None
    assert check()["can_check_updates"] is True

    replies["update.auto"] = {"ok": False, "error": {"code": "failed", "message": "disk"}}
    r = client.post("/api/setup", json=body(code, update_check=answer))
    assert r.status_code == 204  # the device is set up, also when this did not work
    sent = [s["args"] for s in seen if s["command"] == "update.auto"]
    assert sent == ([] if answer is None else [{"enabled": answer}])

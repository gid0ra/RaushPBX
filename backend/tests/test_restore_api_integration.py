"""Restore from the panel and from the setup wizard."""

import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rpbx import backup, backup_jobs, cli, networks
from rpbx.errors import AppError
from rpbx.main import create_app
from rpbx.network import PUBLIC_ADDRESS_KEY
from tests.test_auth_integration import PW, _clean, _schema, login  # noqa: F401
from tests.test_backup_integration import PASS, content, first, second, sql  # noqa: F401
from tests.test_backups_api_integration import client, finished, set_passphrase  # noqa: F401

pytestmark = pytest.mark.integration

LAN = "192.0.2.0/24"


@pytest.fixture
def restarts(monkeypatch):
    calls = []
    monkeypatch.setattr(backup_jobs, "restart", lambda: calls.append(1))
    return calls


def wait(jobs):
    for _ in range(400):
        if not jobs.running:
            return
        time.sleep(0.05)
    raise AssertionError("still running")


def put(settings, key, value):
    sql(settings, "INSERT INTO app_settings (key, value) VALUES ($1, $2)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value", key, json.dumps(value))  # fmt: skip


def get(settings, key):
    found = sql(settings, "SELECT value FROM app_settings WHERE key = $1", key)
    return json.loads(found[0][0]) if found else None


def code(response):
    return response.json()["error"]["code"]


def test_restore_in_the_panel(client, restarts):  # noqa: F811
    s = client.settings
    put(s, networks.MANAGEMENT_KEY, ["198.51.100.0/24"])
    put(s, PUBLIC_ADDRESS_KEY, "203.0.113.1")
    name = asyncio.run(backup.create(s, PASS)).name
    # Afterwards the device moved to another network and got another extension.
    put(s, networks.MANAGEMENT_KEY, [LAN])
    sql(s, "DELETE FROM app_settings WHERE key = $1", PUBLIC_ADDRESS_KEY)
    sql(s, "UPDATE extensions SET number = '1009'")

    url = f"/api/backups/{name}/restore"
    assert code(client.post(url, json={"passphrase": "wrong"})) == "backup.wrong_passphrase"
    assert not restarts and not client.get("/api/backups").json()["running"]
    started = client.post(url, json={"passphrase": PASS})
    assert started.status_code == 202 and started.json()["restoring"]
    wait(client.app.state.backups)
    assert restarts == [1]
    assert sql(s, "SELECT number FROM extensions") == [("1001",)]
    # The way to the panel stays the one of today.
    assert get(s, networks.MANAGEMENT_KEY) == [LAN] and get(s, PUBLIC_ADDRESS_KEY) is None
    assert client.get("/api/backups").status_code == 401  # signed out

    # The state from before is in the safety backup.
    newest = backup.files(s)[0]
    assert newest.name != name
    asyncio.run(backup.restore(s, newest, PASS, "test"))
    assert sql(s, "SELECT number FROM extensions") == [("1009",)]


def test_failed_restore_changes_nothing_and_says_why(client, restarts, monkeypatch):  # noqa: F811
    s = client.settings
    path = asyncio.run(backup.create(s, PASS))
    data = path.read_bytes()
    path.write_bytes(data[:-1])
    before = content(s)
    client.post(f"/api/backups/{path.name}/restore", json={"passphrase": PASS})
    wait(client.app.state.backups)
    state = client.get("/api/backups").json()  # still signed in
    assert state["restore_error"] == "backup.damaged" and not restarts
    assert content(s) == before

    # Without a safety backup there is no restore.
    path.write_bytes(data)
    monkeypatch.setattr(backup, "RESERVE", 1 << 60)
    client.post(f"/api/backups/{path.name}/restore", json={"passphrase": PASS})
    wait(client.app.state.backups)
    assert client.get("/api/backups").json()["restore_error"] == "backup.no_space"
    assert content(s) == before and not restarts


def test_a_backup_without_an_admin_is_refused(client, restarts):  # noqa: F811
    s = client.settings
    sql(s, "UPDATE users SET is_active = false")
    path = asyncio.run(backup.create(s, PASS))
    sql(s, "UPDATE users SET is_active = true")
    client.post(f"/api/backups/{path.name}/restore", json={"passphrase": PASS})
    wait(client.app.state.backups)
    assert client.get("/api/backups").json()["restore_error"] == "backup.no_admin"


def test_upload(client, monkeypatch):  # noqa: F811
    s = client.settings
    path = asyncio.run(backup.create(s, PASS))
    data = path.read_bytes()
    path.unlink()
    sent = client.post("/api/backups/upload", params={"name": f"x ({path.name})"}, content=data)
    assert [f["name"] for f in sent.json()["files"]] == [path.name]
    assert path.read_bytes() == data

    # A backup that is there is never replaced, and a date that is none cannot break the list.
    for name in (
        path.name,
        "raushpbx-20269999-999999.tar.gz.age",
        "raushpbx-29990101-000000.tar.gz.age",
    ):
        path.write_bytes(b"the first one")
        others = {p.name for p in backup.files(s)}
        sent = client.post("/api/backups/upload", params={"name": name}, content=data)
        assert sent.status_code == 200 and path.read_bytes() == b"the first one"
        (new,) = {f["name"] for f in sent.json()["files"]} - others
        assert new != name and backup.created(new)
        Path(s.backup_dir, new).unlink()
    Path(s.backup_dir, "raushpbx-20261301-000000.tar.gz.age").write_bytes(b"x")
    assert len(client.get("/api/backups").json()["files"]) == 1
    Path(s.backup_dir, "raushpbx-20261301-000000.tar.gz.age").unlink()
    path.unlink()

    for bad in (b"", b"age", b"PK\3\4" * 100):
        assert code(client.post("/api/backups/upload", content=bad)) == "backup.damaged"
    named = client.post("/api/backups/upload", params={"name": "../../etc/x"}, content=data).json()
    assert len(named["files"]) == 1 and backup.NAME.fullmatch(named["files"][0]["name"])
    monkeypatch.setattr(backup, "RESERVE", 1 << 60)
    assert code(client.post("/api/backups/upload", content=data)) == "backup.no_space"
    left = {p.name for p in Path(s.backup_dir).iterdir()} - {named["files"][0]["name"]}
    assert left <= {".lock"}
    client.post("/api/auth/logout")
    assert client.post("/api/backups/upload", content=data).status_code == 401


def test_new_device_from_a_backup(first, second, restarts):  # noqa: F811
    put(first, networks.PHONE_KEY, ["198.51.100.0/25", "198.51.100.128/25"])
    put(first, networks.MANAGEMENT_KEY, ["198.51.100.0/24"])
    put(first, PUBLIC_ADDRESS_KEY, "203.0.113.1")
    path = asyncio.run(backup.create(first, PASS))
    second.lan_cidr = LAN
    via = {"X-Real-IP": "192.0.2.7"}
    app = create_app(second)
    with TestClient(app, client=("127.0.0.1", 5000), headers=via) as c:
        args = cli.build_parser().parse_args(["setup-code"])
        right = {"X-Setup-Code": asyncio.run(cli.run(args, second))}

        def send(headers):
            return c.post(
                "/api/setup/backup", params={"name": path.name}, content=path.read_bytes(),
                headers=headers,
            )  # fmt: skip

        assert send({}).status_code == 422
        assert code(send({"X-Setup-Code": "AAAA-AAAA"})) == "setup.wrong_code"
        assert not backup.files(second)
        name = send(right).json()["name"]
        body = {"code": right["X-Setup-Code"], "name": name, "passphrase": "wrong"}
        assert code(c.post("/api/setup/restore", json=body)) == "backup.wrong_passphrase"
        assert c.post("/api/setup/restore", json=body | {"passphrase": PASS}).status_code == 202
        done = {"code": body["code"], "language": "en", "username": "eve", "password": PW,
                "phone": [LAN], "management": [LAN], "timezone": "UTC"}  # fmt: skip
        assert code(c.post("/api/setup", json=done)) in ("backup.busy", "setup.done")
        wait(app.state.backups)
        assert restarts == [1]
    # Whoever set it up can still reach it, and the phones of the backup may register.
    assert get(second, networks.MANAGEMENT_KEY) is None
    assert get(second, networks.PHONE_KEY) == [LAN, "198.51.100.0/24"]
    assert get(second, PUBLIC_ADDRESS_KEY) == "203.0.113.1"
    with TestClient(create_app(second), client=("127.0.0.1", 5000), headers=via) as c:
        assert not c.get("/api/setup").json()["needed"]
        assert login(c, "admin", PW).status_code == 200
        assert code(send(right)) == "setup.done"


def test_no_restore_when_somebody_finished_the_setup_first(first, second, restarts):  # noqa: F811
    path = asyncio.run(backup.create(first, PASS))
    app = create_app(first)  # it has users
    with TestClient(app, client=("127.0.0.1", 5000)) as c:

        async def begin():
            await app.state.backups.begin_restore(path, PASS, "setup", new_device=True)

        with pytest.raises(AppError) as error:
            c.portal.call(begin)
        assert error.value.code == "setup.done" and not app.state.backups.restoring
    assert not restarts

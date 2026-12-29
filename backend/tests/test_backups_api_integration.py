"""Backups from the panel: pass phrase, background job, retention, full disk, schedule."""

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pyrage import passphrase as other_age

from rpbx import backup, backup_jobs
from rpbx.api import backups as api_backups
from rpbx.crypto import SecretBox
from rpbx.main import create_app
from tests.test_auth_integration import PW, _clean, _schema, login  # noqa: F401
from tests.test_backup_integration import device, first, second, sql  # noqa: F401

pytestmark = pytest.mark.integration

PASS = "a long pass phrase"
PLAN = {"enabled": False, "time": "03:00", "weekday": None}


@pytest.fixture
def client(first):  # noqa: F811
    with TestClient(create_app(first), client=("127.0.0.1", 5000)) as c:
        c.settings = first
        assert login(c, "admin", PW).status_code == 200
        yield c


def set_passphrase(client, **plan):
    r = client.put("/api/backups/settings", json=PLAN | plan | {"passphrase": PASS})
    assert r.status_code == 200, r.text
    return r.json()


def finished(client):
    for _ in range(200):
        state = client.get("/api/backups").json()
        if not state["running"]:
            return state
        time.sleep(0.05)
    raise AssertionError("still running")


def old_files(settings, count):
    names = [f"raushpbx-2026010{i}-030000.tar.gz.age" for i in range(1, count + 1)]
    for name in names:
        Path(settings.backup_dir, name).write_bytes(b"old")
    return names


def test_make_download_and_delete(client):
    assert client.post("/api/backups").json()["error"]["code"] == "backup.passphrase_needed"
    short = client.put("/api/backups/settings", json=PLAN | {"passphrase": "short"})
    assert short.json()["error"]["code"] == "backup.passphrase_too_short"
    state = set_passphrase(client)
    assert state["passphrase_set"] and PASS not in json.dumps(state)
    stored = sql(client.settings, "SELECT value::text FROM app_settings")
    assert PASS not in str(stored)

    assert client.post("/api/backups").status_code == 202
    state = finished(client)
    assert state["last_error"] is None and state["last_good"]
    [file] = state["files"]
    got = client.get(f"/api/backups/{file['name']}")
    assert len(got.content) == file["size"] and file["name"] in got.headers["content-disposition"]
    assert other_age.decrypt(got.content, PASS)
    with pytest.raises(Exception, match=r"(?i)decrypt|incorrect|failed"):
        other_age.decrypt(got.content, "another pass phrase")

    for bad in ("raushpbx-20270101-000000.tar.gz.age", "..%2f.env", ".lock"):
        assert client.get(f"/api/backups/{bad}").status_code in (404, 422)
    assert client.delete(f"/api/backups/{file['name']}").status_code == 204
    assert client.get("/api/backups").json()["files"] == []
    actions = {a for (a,) in sql(client.settings, "SELECT action FROM audit_log")}
    assert actions >= {
        "backup.settings_changed", "backup.started", "backup.downloaded", "backup.deleted"
    }  # fmt: skip
    details = sql(client.settings, "SELECT details::text FROM audit_log")
    assert PASS not in str(details)


def test_only_seven_are_kept_after_a_good_one(client):
    set_passphrase(client)
    names = old_files(client.settings, 8)
    client.post("/api/backups")
    left = [f["name"] for f in finished(client)["files"]]
    assert len(left) == 7 and left[1:] == sorted(names, reverse=True)[:6]


def test_full_disk_stops_the_backup_and_keeps_everything(client, monkeypatch):
    set_passphrase(client)
    names = old_files(client.settings, 8)
    monkeypatch.setattr(backup, "RESERVE", 1 << 60)
    client.post("/api/backups")
    state = finished(client)
    assert state["last_error"] == "backup.no_space" and state["last_good"] is None
    assert [f["name"] for f in state["files"]] == sorted(names, reverse=True)
    hidden = {p.name for p in Path(client.settings.backup_dir).iterdir()} - set(names)
    assert hidden <= {".lock"}  # nothing half-written stays

    monkeypatch.undo()
    client.post("/api/backups")
    assert finished(client)["last_error"] is None


def test_leftovers_of_a_power_cut_are_removed(client):
    folder = Path(client.settings.backup_dir)
    (folder / ".work-abc").mkdir()
    (folder / ".work-abc/cdr").write_text("x")
    (folder / ".raushpbx-20270101-000000.tar.gz.age.part").write_text("x")
    set_passphrase(client)
    client.post("/api/backups")
    finished(client)
    assert not list(folder.glob(".work*")) and not list(folder.glob(".*part"))


def test_missed_schedule_runs_at_the_next_start(first):  # noqa: F811
    now = datetime.now(UTC)
    plan = {
        "enabled": True,
        "time": "03:00",
        "weekday": None,
        "since": (now - timedelta(days=3)).isoformat(),
        "passphrase_enc": SecretBox(first.secret_key).encrypt(PASS),
    }
    sql(first, "INSERT INTO app_settings (key, value) VALUES ('backup.settings', $1)",
        json.dumps(plan))  # fmt: skip
    for _ in range(2):  # the second start does not make another one
        with TestClient(create_app(first), client=("127.0.0.1", 5000)) as c:
            assert login(c, "admin", PW).status_code == 200
            time.sleep(1.5)
            assert len(finished(c)["files"]) == 1


def test_schedule_moves_with_a_restore(first, second):  # noqa: F811
    """The stored pass phrase is readable with the new device's key; the old status is gone."""
    import asyncio

    plan = {"enabled": True, "passphrase_enc": SecretBox(first.secret_key).encrypt(PASS)}
    sql(first, "INSERT INTO app_settings (key, value) VALUES ('backup.settings', $1),"
        " ('backup.status', '{\"ok\": false}')", json.dumps(plan))  # fmt: skip
    file = asyncio.run(backup.create(first, PASS))
    asyncio.run(backup.restore(second, file, PASS, "test"))
    [(value,)] = sql(second, "SELECT value FROM app_settings WHERE key = 'backup.settings'")
    assert SecretBox(second.secret_key).decrypt(json.loads(value)["passphrase_enc"]) == PASS
    assert not sql(second, "SELECT 1 FROM app_settings WHERE key = $1", backup.STATUS_KEY)


def test_operator_sees_no_backups(client):
    assert backup_jobs.KEEP == 7
    client.post("/api/auth/logout")
    assert client.get("/api/backups").status_code == 401


def test_a_backup_that_ends_during_the_request_is_not_final_yet(client, monkeypatch):
    jobs = client.app.state.backups

    class Job:
        def done(self):
            return False

    real = api_backups.pbx_timezone

    async def ends_now(db):  # after the stored result was read
        jobs._job = None
        return await real(db)

    monkeypatch.setattr(api_backups, "pbx_timezone", ends_now)
    jobs._job = Job()
    assert client.get("/api/backups").json()["running"] is True
    assert client.get("/api/backups").json()["running"] is False

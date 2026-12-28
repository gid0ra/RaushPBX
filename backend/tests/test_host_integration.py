"""Host service: optional, admin only, every command in the audit log."""

import asyncio
import json
import threading

import pytest
from sqlalchemy import select

from rpbx.models import AuditLog

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

INFO = {
    "hostname": "pbx",
    "os": "Debian GNU/Linux 13 (trixie)",
    "kernel": "6.12.0",
    "uptime_seconds": 60,
    "disk_total_bytes": 100,
    "disk_free_bytes": 40,
    "reboot_required": False,
}


@pytest.fixture
def host(settings, tmp_path):
    """A host service that answers with ``replies[command]``; sets the socket in the settings."""
    settings.hostd_socket = str(tmp_path / "hostd.sock")
    replies = {
        "hello": {"ok": True, "result": {"protocol": 1, "commands": ["host.info"]}},
        "host.info": {"ok": True, "result": INFO},
    }
    seen = []

    async def on_connect(reader, writer):
        request = json.loads(await reader.readline())
        seen.append(request)
        reply = replies[request["command"]]
        writer.write(reply if isinstance(reply, bytes) else json.dumps(reply).encode() + b"\n")
        await writer.drain()
        writer.close()

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    server = asyncio.run_coroutine_threadsafe(
        asyncio.start_unix_server(on_connect, settings.hostd_socket), loop
    ).result(5)
    yield replies, seen
    loop.call_soon_threadsafe(server.close)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)


def _audit():
    stmt = select(AuditLog).where(AuditLog.action.like("host.%")).order_by(AuditLog.id)
    rows = asyncio.run(_query(stmt))
    return [(r.actor, r.action, r.target) for r in rows]


def test_without_the_service(client, settings):
    login(client, "admin")
    assert client.get("/api/host").json() == {"available": False, "commands": []}
    r = client.post("/api/host/info")
    assert r.status_code == 503 and r.json()["error"]["code"] == "host.unavailable"
    settings.hostd_socket = "/nowhere/hostd.sock"
    assert client.get("/api/host").json()["available"] is False


def test_command_with_audit(host, client):
    _, seen = host
    login(client, "admin")
    assert client.get("/api/host").json() == {"available": True, "commands": ["host.info"]}
    assert _audit() == []
    assert client.post("/api/host/info").json() == INFO
    assert seen[-1]["command"] == "host.info" and seen[-1]["args"] == {}
    entries = _audit()
    assert [e[1:] for e in entries] == [("host.command", "host.info")]
    assert entries[0][0] == seen[-1]["user"]


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ({"ok": False, "error": {"code": "failed", "message": "x"}}, "host.command_failed"),
        (b"nonsense\n", "host.unavailable"),
        (b"", "host.unavailable"),
    ],
)
def test_failures_are_audited_too(host, client, reply, code):
    host[0]["host.info"] = reply
    login(client, "admin")
    assert client.post("/api/host/info").json()["error"]["code"] == code
    assert [e[1] for e in _audit()] == ["host.command", "host.command_failed"]


def test_operator_may_not_run_commands(host, client):
    login(client, "oper")
    assert client.get("/api/host").json()["available"] is True
    assert client.post("/api/host/info").status_code == 403
    assert [s["command"] for s in host[1]] == ["hello"]


class Calls:
    async def active_calls(self):
        return 2


def test_update_page(host, client):
    replies, seen = host
    status = {"state": "rolled_back", "target": "99.0.0", "error": "check_failed", "checked": 5.5}
    news = {"version": "99.0.1", "notes": "News"}
    replies["update.status"] = {
        "ok": True,
        "result": {"unavailable": None, "requested": False, "status": status | {"latest": news}},
    }
    client.app.state.ami = Calls()
    login(client, "admin")
    data = client.get("/api/update").json()
    assert data["latest"] == news and data["active_calls"] == 2 and data["running"] is False
    assert (data["state"], data["target"], data["error"]) == (
        "rolled_back",
        "99.0.0",
        "check_failed",
    )
    assert _audit() == []  # the page asks every few seconds

    # What is not newer than the running version is not offered.
    status["latest"] = {"version": "0.0.1", "notes": ""}
    replies["update.status"]["result"] = {"unavailable": None, "requested": True, "status": status}
    data = client.get("/api/update").json()
    assert data["latest"] is None and data["running"] is True

    replies["update.install"] = replies["update.check"] = {"ok": True, "result": {}}
    assert client.post("/api/update/install", json={"version": "99.0.1"}).status_code == 202
    assert seen[-1]["args"] == {"version": "99.0.1", "user": seen[-1]["user"]}
    assert client.post("/api/update/check").status_code == 202
    assert [e[2] for e in _audit()] == ["update.install", "update.check"]
    for bad in ("99.0", "99.0.1; id", "../99.0.1"):
        assert client.post("/api/update/install", json={"version": bad}).status_code == 422


def test_update_page_without_the_service(client):
    login(client, "admin")
    client.app.state.ami = None
    data = client.get("/api/update").json()
    assert data["unavailable"] == "no_service" and data["active_calls"] is None
    assert client.post("/api/update/check").status_code == 503


def test_operator_may_not_update(host, client):
    login(client, "oper")
    assert client.get("/api/update").status_code == 403
    assert client.post("/api/update/install", json={"version": "99.0.1"}).status_code == 403
    assert client.post("/api/update/check").status_code == 403
    assert host[1] == []

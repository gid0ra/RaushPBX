"""rpbx-hostd: fixed commands, checked arguments, only for rpbx_api."""

import json
import os
import socket
import sys
import threading
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "deploy/hostd"))

pytestmark = pytest.mark.skipif(not hasattr(socket, "AF_UNIX") or sys.platform == "win32",
                                reason="needs Linux")  # fmt: skip
if sys.platform != "win32":
    import rpbx_hostd as hostd


@pytest.fixture
def serve(tmp_path, monkeypatch):
    monkeypatch.setitem(
        hostd.COMMANDS,
        "test.echo",
        hostd.Command(lambda word: {"word": word}, {"word": lambda v: v in ("a", "b")}),
    )
    monkeypatch.setitem(hostd.COMMANDS, "test.broken", hostd.Command(lambda: {"x": 1 / 0}))
    monkeypatch.setattr(hostd, "SOCKET_DIR", tmp_path)
    servers = []

    def start(uid=None):
        uids = frozenset({os.getuid() if uid is None else uid})
        server = hostd.Server(tmp_path / "hostd.sock", uids, None)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        servers.append(server)

        def send(data):
            if not isinstance(data, bytes):
                data = json.dumps(data).encode() + b"\n"
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(5)
                s.connect(str(tmp_path / "hostd.sock"))
                try:
                    s.sendall(data)
                    s.shutdown(socket.SHUT_WR)
                    reply = s.makefile("rb").read()
                except (BrokenPipeError, ConnectionResetError):
                    reply = b""  # closed without reading the request
            return json.loads(reply) if reply else None

        return send

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def request(command, args=None, user="admin"):
    return {"command": command, "args": args or {}, "user": user}


def test_known_commands(serve, capfd):
    send = serve()
    assert "host.info" in send(request("hello"))["result"]["commands"]
    info = send(request("host.info"))["result"]
    assert info["uptime_seconds"] > 0 and info["disk_total_bytes"] >= info["disk_free_bytes"]
    assert send(request("test.echo", {"word": "a"})) == {"ok": True, "result": {"word": "a"}}
    lines = [json.loads(line) for line in capfd.readouterr().out.splitlines()]
    assert {"event": "done", "command": "host.info", "user": "admin"} in lines


@pytest.mark.parametrize(
    ("command", "args", "code"),
    [
        ("sh", {}, "unknown_command"),
        ("host.info; id", {}, "unknown_command"),
        ("host.info", {"path": "/etc/shadow"}, "bad_arguments"),
        ("hello", {"x": 1}, "bad_arguments"),
        ("test.echo", {}, "bad_arguments"),
        ("test.echo", {"word": "c"}, "bad_arguments"),
        ("test.echo", {"word": "a", "more": 1}, "bad_arguments"),
        ("test.broken", {}, "failed"),
    ],
)
def test_refused(serve, command, args, code):
    assert serve()(request(command, args))["error"]["code"] == code


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"nonsense\n",
        b"[]\n",
        b"[" * 60000 + b"\n",
        b'{"command": "hello", "args": {}, "user": "a"}',
        b" " * (hostd.MAX_REQUEST if sys.platform != "win32" else 1) + b"\n",
        {"command": "hello", "args": {}},
        {"command": "hello", "args": {}, "user": "a", "sudo": True},
        {"command": 1, "args": {}, "user": "a"},
        {"command": "hello", "args": [], "user": "a"},
        {"command": "hello", "args": {}, "user": "a\nb"},
        {"command": "hello", "args": {}, "user": ""},
    ],
)
def test_bad_requests(serve, data):
    send = serve()
    assert send(data)["error"]["code"] == "bad_request"
    assert send(request("hello"))["ok"]  # still running


def test_other_users_get_no_answer(serve):
    assert serve(os.getuid() + 1)(request("hello")) is None


def test_update_requests(serve, tmp_path, monkeypatch):
    send = serve()
    config = tmp_path / "update.json"
    monkeypatch.setattr(hostd, "UPDATE_CONFIG", config)
    monkeypatch.setattr(hostd, "UPDATE_KEYS", tmp_path / "update/trusted-keys.json")
    install = request("update.install", {"version": "0.9.0", "user": "nima"})
    assert send(request("update.status"))["result"]["unavailable"] == "not_installed"
    assert send(install)["error"]["code"] == "update_unavailable"

    config.write_text(json.dumps({"home": str(tmp_path / "home"), "data": str(tmp_path)}))
    assert send(request("update.status"))["result"]["unavailable"] == "no_keys"
    (tmp_path / "update").mkdir()
    (tmp_path / "update/trusted-keys.json").write_text("{}")
    (tmp_path / "home/.git").mkdir(parents=True)
    assert send(request("update.status"))["result"]["unavailable"] == "managed_by_git"
    (tmp_path / "home/.git").rmdir()

    for version in ("0.9", "0.9.0; id", "../0.9.0", 9, "0.9.0\n"):
        bad = request("update.install", {"version": version, "user": "nima"})
        assert send(bad)["error"]["code"] == "bad_arguments"
    assert send(install)["ok"]
    wish = json.loads((tmp_path / "update-request.json").read_text())
    assert wish == {"action": "install", "version": "0.9.0", "user": "nima"}
    assert send(request("update.check"))["error"]["code"] == "busy"  # the first one stays
    (tmp_path / "update-status.json").write_text('{"state": "done"}')
    result = send(request("update.status"))["result"]
    assert result == {"unavailable": None, "requested": True, "status": {"state": "done"}, "auto_check": None}

    for value in ("yes", 1, None):
        assert send(request("update.auto", {"enabled": value}))["error"]["code"] == "bad_arguments"
    for value in (True, False):
        assert send(request("update.auto", {"enabled": value}))["ok"]
        assert send(request("update.status"))["result"]["auto_check"] is value


def test_firewall_refresh_only_with_a_firewall(serve, tmp_path, monkeypatch):
    send = serve()
    monkeypatch.setattr(hostd, "FIREWALL_RULES", tmp_path / "rpbx.nft")
    assert send(request("firewall.refresh"))["result"] == {"installed": False}
    assert not (tmp_path / "firewall-request").exists()
    (tmp_path / "rpbx.nft").touch()
    assert send(request("firewall.refresh"))["result"] == {"installed": True}
    assert (tmp_path / "firewall-request").exists()


def test_no_docker_socket_in_containers():
    for file in (REPO / "deploy").glob("docker-compose*.yml"):
        assert "docker.sock" not in file.read_text(encoding="utf-8")

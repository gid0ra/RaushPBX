"""Copies on an SFTP server (in this process) and an SMB share (real Samba, when there is one)."""

import asyncio
import os
import threading
from pathlib import Path

import asyncssh
import pytest
from fastapi.testclient import TestClient

from rpbx import backup, backup_copy, backup_jobs
from rpbx.backup_copy import CopyError, Target
from rpbx.main import create_app
from tests.test_auth_integration import PW, _clean, _schema, login  # noqa: F401
from tests.test_backup_integration import first, restore, second, sql  # noqa: F401
from tests.test_backups_api_integration import client, finished, set_passphrase  # noqa: F401

pytestmark = pytest.mark.integration

SECRET = "target-password"
SMB = os.environ.get("RPBX_TEST_SMB")  # host:port/share/folder of tests/samba.sh
NAME = "raushpbx-20270101-030000.tar.gz.age"


class Sftp:
    """An SFTP server in a thread, with faults to switch on."""

    def __init__(self, root: Path) -> None:
        self.root, self.key, self.port = root, asyncssh.generate_private_key("ssh-ed25519"), 0
        self.full = self.damage = False
        self.start()

    def start(self):
        outer, ready = self, threading.Event()

        class Auth(asyncssh.SSHServer):
            def begin_auth(self, username):
                return True

            def password_auth_supported(self):
                return True

            def validate_password(self, username, password):
                return (username, password) == ("nas", SECRET)

        class Files(asyncssh.SFTPServer):
            def __init__(self, chan):
                super().__init__(chan, chroot=str(outer.root))

            def write(self, file_obj, offset, data):
                if outer.full:
                    raise asyncssh.SFTPFailure("Failure")  # what OpenSSH says
                return super().write(file_obj, offset, b"x" * len(data) if outer.damage else data)

            def statvfs(self, path):
                found = os.statvfs(outer.root)
                if not outer.full:
                    return found
                return os.statvfs_result((*found[:3], 0, 0, *found[5:]))

        async def serve():
            self.stopped = asyncio.Event()
            self.loop = asyncio.get_running_loop()
            server = await asyncssh.listen(
                "127.0.0.1", self.port, server_factory=Auth, sftp_factory=Files,
                server_host_keys=[self.key]
            )  # fmt: skip
            self.port = server.get_port()
            ready.set()
            await self.stopped.wait()
            server.close()
            await server.wait_closed()

        self.thread = threading.Thread(target=lambda: asyncio.run(serve()))
        self.thread.start()
        ready.wait(10)

    def stop(self):
        if self.thread.is_alive():
            self.loop.call_soon_threadsafe(self.stopped.set)
            self.thread.join(10)

    def files(self):
        return sorted(p.name for p in (self.root / "backups").iterdir())


@pytest.fixture
def server(tmp_path):
    (tmp_path / "nas/backups").mkdir(parents=True)
    s = Sftp(tmp_path / "nas")
    yield s
    s.stop()


def body(server, **changes):
    key = server.key.export_public_key("openssh").decode().strip()
    return {
        "kind": "sftp", "host": "127.0.0.1", "port": server.port, "folder": "/backups",
        "username": "nas", "password": SECRET, "host_key": key,
    } | changes  # fmt: skip


def code(response):
    return response.json()["error"]["code"]


def test_set_up_copy_and_restore(client, second, server):  # noqa: F811
    set_passphrase(client)
    found = client.post(
        "/api/backups/target/host-key", json={"host": "127.0.0.1", "port": server.port}
    ).json()
    assert found["fingerprint"] == server.key.get_fingerprint()
    put = client.put("/api/backups/target", json=body(server, host_key=found["host_key"]))
    assert put.status_code == 200, put.text
    assert put.json()["target"]["fingerprint"] == found["fingerprint"]
    assert SECRET not in put.text and server.files() == []
    assert SECRET not in str(sql(client.settings, "SELECT value::text FROM app_settings"))
    assert SECRET not in str(sql(client.settings, "SELECT details::text FROM audit_log"))

    client.post("/api/backups")
    state = finished(client)
    assert state["copy_error"] is None and state["copy_good"] and state["problems"] == []
    [name] = server.files()
    assert name == state["files"][0]["name"]
    restore(second, server.root / "backups" / name)
    assert sql(second, "SELECT number FROM extensions") == [("1001",)]


def test_wrong_settings_are_refused(client, server):  # noqa: F811
    def put(**changes):
        return code(client.put("/api/backups/target", json=body(server, **changes)))

    assert put(host_key="") == "backup.host_key_needed"
    assert put(password=None) == "backup.password_needed"
    assert put(password="wrong") == "backup.target_login"
    assert put(folder="/nothing") == "backup.target_not_found"
    assert put(folder="/../x") == "backup.target_invalid"
    assert put(host="a b") == "backup.target_invalid"
    other = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
    assert put(host_key=other) == "backup.host_key_changed"
    server.damage = True
    assert put() == "backup.copy_damaged"
    server.damage, server.full = False, True
    assert put() == "backup.target_full"
    server.stop()
    assert put() == "backup.target_unreachable"
    assert client.get("/api/backups").json()["target"] is None

    server.full = False
    server.start()
    assert client.put("/api/backups/target", json=body(server)).status_code == 200
    # The stored password is used again for the same server, never for another one.
    assert client.put("/api/backups/target", json=body(server, password=None)).status_code == 200
    assert put(password=None, host="localhost") == "backup.password_needed"
    assert put(password=None, host_key=other) == "backup.password_needed"


def test_warning_until_a_good_copy(client, server, monkeypatch):  # noqa: F811
    set_passphrase(client)
    assert client.put("/api/backups/target", json=body(server)).status_code == 200

    def run():
        client.post("/api/backups")
        state = finished(client)
        assert state["last_error"] is None  # the backup itself is good
        return state["copy_error"], state["problems"]

    server.full = True
    assert run() == ("backup.target_full", ["copy_failed"])
    server.full = False
    server.key = asyncssh.generate_private_key("ssh-ed25519")
    server.stop()
    assert run() == ("backup.target_unreachable", ["copy_failed"])
    server.start()
    assert run() == ("backup.host_key_changed", ["copy_failed"])
    assert server.files() == []
    assert client.put("/api/backups/target", json=body(server)).status_code == 200
    assert client.get("/api/backups").json()["problems"] == ["copy_failed"]  # not solved yet
    assert run() == (None, [])


def test_retry_when_the_target_is_back(first, server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(backup_jobs, "RETRY", backup_jobs.timedelta(0))
    with TestClient(create_app(first), client=("127.0.0.1", 5000)) as c:
        c.settings = first
        login(c, "admin", PW)
        set_passphrase(c)
        c.put("/api/backups/target", json=body(server))
        server.stop()
        c.post("/api/backups")
        assert finished(c)["copy_error"] == "backup.target_unreachable"
    server.start()
    with TestClient(create_app(first), client=("127.0.0.1", 5000)) as c:
        login(c, "admin", PW)
        for _ in range(100):
            state = c.get("/api/backups").json()
            if not state["copy_error"]:
                break
            threading.Event().wait(0.1)
        assert state["problems"] == [] and len(state["files"]) == len(server.files()) == 1


def test_only_own_copies_are_removed(client, server):  # noqa: F811
    set_passphrase(client)
    client.put("/api/backups/target", json=body(server))
    names = [f"raushpbx-2026010{i}-030000.tar.gz.age" for i in range(1, 8)]
    for name in [*names, NAME, "holiday.jpg"]:
        (server.root / "backups" / name).write_text("x")
    state = sql(client.settings, "SELECT value::text FROM app_settings WHERE key = 'backup.status'")
    assert state
    sql(client.settings, "UPDATE app_settings SET value = jsonb_set(value, '{copied}', $1)"
        " WHERE key = 'backup.status'", backup.json.dumps(names))  # fmt: skip
    client.post("/api/backups")
    finished(client)
    left = server.files()
    assert names[0] not in left and names[1] in left
    assert NAME in left and "holiday.jpg" in left  # another device's, and somebody's photo


def test_a_target_that_stops_answering_is_given_up(monkeypatch, tmp_path):
    async def run():
        async def silent(_reader, writer):
            await asyncio.sleep(30)
            writer.close()

        server = await asyncio.start_server(silent, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(backup_copy, "STALLED", 2)
        for kind in ("sftp", "smb"):
            key = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
            target = Target(kind, "127.0.0.1", "u", port, "s", "", key.strip(), "p")
            with pytest.raises(CopyError) as error:
                await backup_copy.test(target)
            assert error.value.code == "target_unreachable"
        server.close()

    asyncio.run(run())


@pytest.mark.skipif(not SMB, reason="no Samba (tests/samba.sh)")
def test_smb(tmp_path):
    address, share, folder = (SMB or "").split("/")
    host, port = address.split(":")

    def attempt(file=None, **changes):
        fields = {"kind": "smb", "host": host, "port": int(port), "share": share,
                  "folder": folder, "username": "nas", "password": SECRET}  # fmt: skip
        target = Target(**fields | changes)
        try:
            work = backup_copy.copy(target, file, []) if file else backup_copy.test(target)
            asyncio.run(work)
        except CopyError as exc:
            return exc.code
        return None

    assert attempt() is None
    assert attempt(password="wrong") == "target_login"
    assert attempt(share="nothing") == "target_not_found"
    assert attempt(folder="nothing") == "target_not_found"
    assert attempt(port=1) == "target_unreachable"
    file = tmp_path / NAME
    file.write_bytes(os.urandom(3_000_000))
    assert attempt(file) is None
    assert attempt(file) is None  # again, over the first one
    file.write_bytes(bytes(40_000_000))  # the share has 20 MB
    assert attempt(file) == "target_full"


def test_a_copy_that_never_ends_is_given_up():
    """The answers of the server come in time, but they do not stop."""

    class Endless:
        reads = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def read(self, count):
            self.reads += 1
            assert self.reads < 5
            return b"x" * count

    file = Endless()

    class Server:
        def open(self, *_args):
            return file

    size, _ = asyncio.run(backup_copy._Sftp(Server(), "").digest("x", 1000))
    assert size > 1000 and file.reads == 1

"""Voicemail messages API against real PostgreSQL + Redis, with a fake AMI."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.asterisk.ami import AmiError
from rpbx.main import create_app
from rpbx.models import AuditLog

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401
from .test_voicemail_unit import write_message

pytestmark = pytest.mark.integration


class FakeAmi:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def voicemail_move(self, *args):
        if self.fail:
            raise AmiError("down")
        self.calls.append(("move", *args))

    async def voicemail_remove(self, *args):
        if self.fail:
            raise AmiError("down")
        self.calls.append(("remove", *args))


@pytest.fixture
def spool(tmp_path):
    return tmp_path


@pytest.fixture
def client(settings, spool):
    settings.voicemail_dir = str(spool)
    with TestClient(create_app(settings)) as c:
        c.app.state.ami = FakeAmi()
        yield c


def _setup(admin, spool=None):
    for n, vm in (("1001", True), ("1002", False)):
        resp = admin.post(
            "/api/extensions", json={"number": n, "display_name": f"Desk {n}", "voicemail": vm}
        )
        assert resp.status_code == 201, resp.text
    if spool is not None:
        write_message(spool, "1001", "INBOX", 0, "1798063041-00000000", '"Ali" <1002>')
        write_message(spool, "1001", "Old", 0, "1798000000-000000ff", "Unknown", 1798000000)


def test_messages(client, spool):
    admin = login(client, "admin")
    _setup(admin, spool)
    assert admin.get("/api/voicemail").json() == [
        {"number": "1001", "display_name": "Desk 1001", "new": 1, "old": 1}
    ]
    msgs = admin.get("/api/voicemail/1001/messages").json()
    assert [(m["id"], m["folder"]) for m in msgs] == [
        ("1798063041-00000000", "new"),
        ("1798000000-000000ff", "old"),
    ]
    assert msgs[0]["caller_number"] == "1002" and msgs[0]["caller_name"] == "Ali"
    assert msgs[0]["duration_seconds"] == 9
    assert admin.get("/api/voicemail/1002/messages").json()["error"]["code"] == (
        "voicemail.not_found"
    )

    # Listening is audited once, not for every part the browser fetches; a request for a
    # part only is a listen too.
    audio = admin.get("/api/voicemail/1001/messages/1798063041-00000000/audio")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
    part = admin.get(
        "/api/voicemail/1001/messages/1798063041-00000000/audio", headers={"Range": "bytes=10-"}
    )
    assert part.status_code == 206
    part = admin.get(
        "/api/voicemail/1001/messages/1798000000-000000ff/audio", headers={"Range": "bytes=10-"}
    )
    assert part.status_code == 206
    resp = admin.get("/api/voicemail/1001/messages/1798063041-00000001/audio")
    assert resp.json()["error"]["code"] == "voicemail.message_not_found"
    assert admin.get("/api/voicemail/1001/messages/..%2Fx/audio").status_code in (404, 422)

    # Heard and delete go through AMI.
    ami = client.app.state.ami
    msg = "/api/voicemail/1001/messages/1798063041-00000000"
    assert admin.post(f"{msg}/heard").status_code == 204
    assert admin.post("/api/voicemail/1001/messages/1798000000-000000ff/heard").status_code == 204
    assert admin.delete(msg).status_code == 204
    assert ami.calls == [
        ("move", "rpbx", "1001", "INBOX", "1798063041-00000000", "Old"),
        ("remove", "rpbx", "1001", "INBOX", "1798063041-00000000"),
    ]
    actions = asyncio.run(_query(select(AuditLog.action).order_by(AuditLog.id)))
    assert actions.count("voicemail.listen") == 2
    assert actions.count("voicemail.delete") == 1

    client.app.state.ami = FakeAmi(fail=True)
    assert admin.delete(msg).json()["error"]["code"] == "voicemail.unavailable"


def test_operator_sees_counts_only(client, spool):
    admin = login(client, "admin")
    _setup(admin, spool)
    client.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/voicemail").json()[0]["new"] == 1
    assert oper.get("/api/voicemail/1001/messages").status_code == 403
    msg = "/api/voicemail/1001/messages/1798063041-00000000"
    assert oper.get(f"{msg}/audio").status_code == 403
    assert oper.delete(msg).status_code == 403


def test_deleting_the_extension_deletes_its_mailbox(client, spool):
    admin = login(client, "admin")
    _setup(admin, spool)
    (spool / "rpbx" / "1001" / "unavail.wav").write_bytes(b"greeting")
    # Voicemail turned off later: the mailbox is deleted with the extension all the same.
    write_message(spool, "1002", "Family", 0, "1798000000-00000001", "1")
    assert admin.delete("/api/extensions/1001").status_code == 204
    assert admin.delete("/api/extensions/1002").status_code == 204
    assert sorted(p.name for p in (spool / "rpbx").iterdir()) == []
    assert client.app.state.ami.calls == []


def test_new_extension_starts_with_an_empty_mailbox(client, spool):
    # A message left in the old mailbox after its extension was deleted (Asterisk had not
    # reloaded yet), or a mailbox left by a failed earlier delete, never reaches the new owner.
    write_message(spool, "1001", "INBOX", 0, "1798063041-00000000", '"Ali" <1002>')
    write_message(spool, "1003", "INBOX", 0, "1798063041-00000003", "1")
    admin = login(client, "admin")
    _setup(admin)
    assert admin.get("/api/voicemail").json()[0]["new"] == 0
    assert not (spool / "rpbx" / "1001").exists()
    csv = "number,display_name,enabled\n1003,Desk 1003,true\n"
    resp = admin.post(
        "/api/extensions/import",
        params={"dry_run": "false"},
        files={"file": ("x.csv", csv.encode(), "text/csv")},
    )
    assert resp.json()["created"] == 1, resp.text
    assert not (spool / "rpbx" / "1003").exists()


def test_no_storage(settings):
    with TestClient(create_app(settings)) as c:
        admin = login(c, "admin")
        _setup(admin)
        assert admin.get("/api/voicemail").json()[0]["new"] == 0
        resp = admin.get("/api/voicemail/1001/messages")
        assert resp.json()["error"]["code"] == "voicemail.unavailable"

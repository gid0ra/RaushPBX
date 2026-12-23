"""Status: AMI client (fake AMI server), contact parsing, extension state."""

import asyncio

import pytest

from rpbx.asterisk.ami import AmiClient, AmiError, parse_message
from rpbx.status import (
    contact_from_ami,
    extension_state,
    member_state,
    parse_queues,
    trunk_state,
)

CONTACT = {
    "Event": "ContactList",
    "ObjectName": "1001;@4c5a8f1e",
    "ViaAddr": "10.0.0.9",
    "Uri": "sip:1001@172.30.20.101:52144;ob",
    "UserAgent": "Linphone/5.2",
    "Status": "Reachable",
    "RoundtripUsec": "12345",
    "ExpirationTime": "1798000000",
    "CallId": "secret-call-id",
}


def test_parse_message():
    assert parse_message("Response: Success\r\nMessage: a: b\r\n") == {
        "Response": "Success",
        "Message": "a: b",
    }


def test_contact_from_ami():
    c = contact_from_ami(CONTACT)
    assert c["aor"] == "1001"
    assert (c["ip"], c["port"]) == ("172.30.20.101", 52144)
    assert c["user_agent"] == "Linphone/5.2"
    assert c["rtt_ms"] == 12.3
    assert c["expires_at"].startswith("2026-")
    assert "CallId" not in c and "secret-call-id" not in str(c)


def test_contact_from_ami_sparse():
    c = contact_from_ami(
        {"ObjectName": "1002;@x", "Uri": "sip:1002@host.lan", "RoundtripUsec": "N/A"}
    )
    assert (c["ip"], c["port"], c["rtt_ms"], c["status"]) == ("host.lan", None, None, "Unknown")


@pytest.mark.parametrize(
    ("enabled", "statuses", "up", "state"),
    [
        (False, ["Reachable"], True, "disabled"),
        (True, [], False, "unknown"),
        (True, [], True, "offline"),
        (True, ["Unreachable"], True, "unreachable"),
        (True, ["Unreachable", "Reachable"], True, "online"),
    ],
)
def test_extension_state(enabled, statuses, up, state):
    assert extension_state(enabled, [{"status": s} for s in statuses], up) == state


def _block(msg):
    return ("".join(f"{k}: {v}\r\n" for k, v in msg.items()) + "\r\n").encode()


async def _fake_ami(contacts, password="pw"):
    async def handle(reader, writer):
        writer.write(b"Asterisk Call Manager/11.0.0\r\n")
        while True:
            try:
                data = await reader.readuntil(b"\r\n\r\n")
            except asyncio.IncompleteReadError:
                break
            msg = parse_message(data.decode())
            aid = msg.get("ActionID", "")
            if msg["Action"] == "Login":
                ok = msg.get("Secret") == password and msg.get("Events") == "off"
                writer.write(_block({"Response": "Success" if ok else "Error", "ActionID": aid}))
            elif msg["Action"] == "PJSIPShowContacts":
                if not contacts:
                    writer.write(
                        _block(
                            {"Response": "Error", "ActionID": aid, "Message": "No Contacts found"}
                        )
                    )
                else:
                    writer.write(
                        _block({"Response": "Success", "ActionID": aid, "EventList": "start"})
                    )
                    for c in contacts:
                        writer.write(_block({**c, "ActionID": aid}))
                    writer.write(
                        _block(
                            {
                                "Event": "ContactListComplete",
                                "ActionID": aid,
                                "EventList": "Complete",
                            }
                        )
                    )
            elif msg["Action"] == "QueueStatus":
                writer.write(_block({"Response": "Success", "ActionID": aid, "EventList": "start"}))
                for e in QUEUE_EVENTS:
                    writer.write(_block({**e, "ActionID": aid}))
                writer.write(
                    _block(
                        {"Event": "QueueStatusComplete", "ActionID": aid, "EventList": "Complete"}
                    )
                )
            elif msg["Action"] == "Logoff":
                writer.write(_block({"Response": "Goodbye"}))
                break
            await writer.drain()
        writer.close()

    return await asyncio.start_server(handle, "127.0.0.1", 0)


def _run(contacts, password="pw"):
    async def go():
        server = await _fake_ami(contacts)
        port = server.sockets[0].getsockname()[1]
        try:
            return await AmiClient("127.0.0.1", port, "rpbx", password).pjsip_contacts()
        finally:
            server.close()

    return asyncio.run(go())


def test_ami_contacts():
    events = _run([CONTACT, {**CONTACT, "ObjectName": "1002;@y"}])
    assert [e["ObjectName"] for e in events] == ["1001;@4c5a8f1e", "1002;@y"]


def test_ami_no_contacts():
    assert _run([]) == []


def test_ami_bad_login():
    with pytest.raises(AmiError, match="login"):
        _run([CONTACT], password="wrong")


def test_ami_unreachable():
    with pytest.raises(AmiError):
        asyncio.run(AmiClient("127.0.0.1", 1, "rpbx", "pw", timeout=1).pjsip_contacts())


def test_static_trunk_contact_maps_to_its_aor():
    event = {**CONTACT, "ObjectName": "trunk-sim@@9f2c", "Uri": "sip:127.0.0.1:5090"}
    contact = contact_from_ami(event)
    assert contact["aor"] == "trunk-sim"
    assert (contact["ip"], contact["port"]) == ("127.0.0.1", 5090)


@pytest.mark.parametrize(
    ("enabled", "type_", "registration", "statuses", "up", "expected"),
    [
        (False, "registration", "Registered", [], True, "disabled"),
        (True, "registration", "Registered", [], False, "unknown"),
        (True, "registration", "Registered", [], True, "registered"),
        (True, "registration", "Rejected", ["Reachable"], True, "rejected"),
        (True, "registration", "Unregistered", [], True, "not_registered"),
        (True, "registration", None, [], True, "not_registered"),
        (True, "ip", None, ["Reachable"], True, "reachable"),
        (True, "ip", None, ["Unreachable"], True, "unreachable"),
        (True, "ip", None, [], True, "unknown"),
    ],
)
def test_trunk_state(enabled, type_, registration, statuses, up, expected):
    contacts = [{"status": s} for s in statuses]
    assert trunk_state(enabled, type_, registration, contacts, up) == expected


QUEUE_EVENTS = [
    {"Event": "QueueParams", "Queue": "rpbx-2200", "Max": "0", "Strategy": "ringall",
     "Calls": "2", "Holdtime": "12", "TalkTime": "95", "Completed": "7", "Abandoned": "1"},
    {"Event": "QueueMember", "Queue": "rpbx-2200", "Name": "1001", "Status": "1",
     "Paused": "0", "InCall": "0", "CallsTaken": "4", "LastCall": "1798058000"},
    {"Event": "QueueMember", "Queue": "rpbx-2200", "Name": "1002", "Status": "6",
     "Paused": "0", "InCall": "0", "CallsTaken": "3", "LastCall": "0"},
    {"Event": "QueueEntry", "Queue": "rpbx-2200", "Position": "2", "CallerIDNum": "09120000002",
     "Wait": "5"},
    {"Event": "QueueEntry", "Queue": "rpbx-2200", "Position": "1", "CallerIDNum": "<unknown>",
     "Wait": "41"},
    {"Event": "QueueParams", "Queue": "rpbx-2201", "Calls": "0"},
    {"Event": "QueueMember", "Name": "no queue"},
]  # fmt: skip


def test_ami_queue_status():
    async def go():
        server = await _fake_ami([])
        port = server.sockets[0].getsockname()[1]
        try:
            return await AmiClient("127.0.0.1", port, "rpbx", "pw").queue_status()
        finally:
            server.close()

    events = asyncio.run(go())
    assert [e["Event"] for e in events] == [e["Event"] for e in QUEUE_EVENTS]


def test_parse_queues():
    queues = parse_queues(QUEUE_EVENTS)
    assert set(queues) == {"rpbx-2200", "rpbx-2201"}
    q = queues["rpbx-2200"]
    assert (q["calls"], q["holdtime"], q["talktime"], q["completed"], q["abandoned"]) == (
        2, 12, 95, 7, 1,
    )  # fmt: skip
    assert [m["name"] for m in q["members"]] == ["1001", "1002"]
    assert q["members"][0] == {"name": "1001", "status": 1, "paused": False, "in_call": False,
                               "calls_taken": 4, "last_call": 1798058000}  # fmt: skip
    assert q["callers"] == [
        {"position": 2, "caller_id": "09120000002", "wait": 5},
        {"position": 1, "caller_id": "<unknown>", "wait": 41},
    ]
    assert queues["rpbx-2201"]["members"] == []


@pytest.mark.parametrize(
    ("status", "paused", "in_call", "up", "expected"),
    [
        (1, False, False, True, "available"),
        (1, True, False, True, "paused"),
        (6, False, False, True, "ringing"),
        (7, False, True, True, "ringing"),
        (2, False, False, True, "in_call"),
        (8, False, False, True, "in_call"),
        (1, False, True, True, "in_call"),
        (5, False, False, True, "unavailable"),
        (0, False, False, True, "unavailable"),
        (1, False, False, False, "unknown"),
    ],
)
def test_member_state(status, paused, in_call, up, expected):
    member = {"status": status, "paused": paused, "in_call": in_call}
    assert member_state(member, up) == expected


def test_member_state_not_in_asterisk():
    assert member_state(None, True) == "unknown"

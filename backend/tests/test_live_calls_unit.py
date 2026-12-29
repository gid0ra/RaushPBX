"""Calls in progress from Asterisk's channel list (rpbx.live_calls)."""

from rpbx.live_calls import parse_calls


def channel(name, uid, call, app="", data="", *, context="", exten="s", cid="", bridge="", secs=0):
    return {
        "Event": "CoreShowChannel",
        "Channel": name,
        "Uniqueid": uid,
        "Linkedid": call,
        "Application": app,
        "ApplicationData": data,
        "Context": context,
        "Exten": exten,
        "CallerIDNum": cid or "<unknown>",
        "BridgeId": bridge,
        "Duration": f"{secs // 3600:02}:{secs % 3600 // 60:02}:{secs % 60:02}",
    }


CHANNELS = [
    # an outside caller waits in queue 2200 while 1002 rings
    channel("PJSIP/1002-0000000b", "1.2", "1.1", "AppQueue", "(Outgoing Line)", cid="09120000001"),
    channel(
        "PJSIP/trunk-prov1-0000000a",
        "1.1",
        "1.1",
        "Queue",
        "rpbx-2200,,,,300,,rpbx-picked-up",
        context="rpbx-queue-2200",
        cid="09120000001",
        secs=102,
    ),
    # 1001 talks with 1002
    channel(
        "PJSIP/1001-0000000c",
        "2.1",
        "2.1",
        "Dial",
        "PJSIP/1002,30,U(rpbx-picked-up)",
        context="internal",
        exten="1002",
        cid="1001",
        bridge="b1",
        secs=3700,
    ),
    channel("PJSIP/1002-0000000d", "2.2", "2.1", "AppDial", "(Outgoing Line)", bridge="b1"),
    # Asterisk's own helper channel is not a call
    channel("Local/7@rpbx-smoke-00000001;1", "9.1", "9.1", "Wait"),
]


def test_queue_and_internal_call():
    internal, queued = parse_calls(CHANNELS)
    assert internal == {
        "id": "2.1",
        "direction": "internal",
        "state": "talking",
        "from_number": "1001",
        "to_number": "1002",
        "ringing": [],
        "trunk": "",
        "place": None,
        "place_number": None,
        "seconds": 3700,
    }
    assert queued == {
        "id": "1.1",
        "direction": "inbound",
        "state": "waiting",
        "from_number": "09120000001",
        "to_number": "",
        "ringing": ["1002"],
        "trunk": "prov1",
        "place": "queue",
        "place_number": "2200",
        "seconds": 102,
    }


def one(*channels):
    [call] = parse_calls(list(channels))
    return call


def test_queue_call_answered():
    call = one(
        channel("PJSIP/trunk-p-0000000a", "1", "1", "Queue", "rpbx-2200", cid="021",
                context="rpbx-queue-2200", bridge="x"),
        channel("PJSIP/1002-0000000b", "2", "1", "AppQueue", bridge="x"),
    )  # fmt: skip
    assert (call["state"], call["to_number"], call["ringing"]) == ("talking", "1002", [])


def test_outgoing_call_shows_the_extension_not_its_outside_number():
    dial = "PJSIP/09120000001@trunk-prov1,120,b(rpbx-predial^s^1(trunk-prov1))"
    caller = channel("PJSIP/1001-0000000a", "1", "1", "Dial", dial, cid="02155550000",
                     context="rpbx-dial-main")  # fmt: skip
    callee = channel("PJSIP/trunk-prov1-0000000b", "2", "1", "AppDial")
    call = one(caller, callee)
    assert call["direction"] == "outbound"
    assert call["state"] == "ringing"
    assert (call["from_number"], call["to_number"]) == ("1001", "09120000001")
    assert (call["trunk"], call["ringing"]) == ("prov1", [])
    assert one(caller | {"BridgeId": "x"}, callee | {"BridgeId": "x"})["state"] == "talking"


def test_ring_group_menu_voicemail_and_service():
    call = one(
        channel("PJSIP/1001-0000000a", "1", "1", "Dial", "PJSIP/1002&PJSIP/1003,25",
                context="rpbx-group-2100"),
        channel("PJSIP/1003-0000000b", "3", "1", "AppDial"),
        channel("PJSIP/1002-0000000c", "2", "1", "AppDial"),
    )  # fmt: skip
    assert (call["state"], call["place"], call["ringing"]) == ("ringing", "group", ["1002", "1003"])

    menu = channel("PJSIP/trunk-p-0000000a", "1", "1", "WaitExten", "5", context="rpbx-ivr-2000")
    assert (one(menu)["state"], one(menu)["place_number"]) == ("menu", "2000")

    box = channel("PJSIP/1001-0000000a", "1", "1", "VoiceMail", "1002@rpbx,u",
                  context="rpbx-voicemail", exten="1002")  # fmt: skip
    assert (one(box)["state"], one(box)["to_number"]) == ("voicemail", "1002")

    echo = channel("PJSIP/1001-0000000a", "1", "1", "Echo", context="internal", exten="600")
    assert (one(echo)["state"], one(echo)["to_number"]) == ("other", "600")


def test_after_a_transfer_the_first_channel_is_gone():
    call = one(
        channel("PJSIP/1003-0000000c", "3", "1", "AppDial", bridge="x"),
        channel("PJSIP/1002-0000000b", "2", "1", "Dial", "PJSIP/1003,30", bridge="x", secs=9),
    )
    assert (call["from_number"], call["to_number"], call["state"]) == ("1002", "1003", "talking")


def test_no_calls():
    assert parse_calls([]) == []

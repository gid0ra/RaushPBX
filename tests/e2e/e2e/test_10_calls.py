"""Calls with simulated phones (pjsua): registration, internal calls with two-way audio,
echo test, transfer and hold. Plan items 1-4."""

from __future__ import annotations

import json
import re
import time

import pytest

from e2e import lib
from e2e.conftest import INTERNAL_ONLY_EXT, VOICEMAIL_EXT, VOICEMAIL_PIN, note, record_call
from e2e.lib import (
    DID_CLOSED,
    DID_EXT,
    DID_MENU,
    DID_OPEN,
    GROUP_HUNT,
    GROUP_RINGALL,
    MENU,
    PREFIX,
    QUEUE,
    TONE_PEER,
    TONE_PHONE,
    TONE_SIM,
    Phone,
    heard,
)

pytestmark = pytest.mark.usefixtures("data")
RINGING = r"Incoming Request msg INVITE|Incoming call"


def phone(pw, number, **kw) -> Phone:
    return Phone(number, pw[number], **kw)


def talk(a: Phone, b: Phone, seconds: float = 4):
    """A calls B (auto-answer); both talk for ``seconds``; A hangs up."""
    at_b = b.mark()
    at_a = a.call(b.number)
    a.wait_confirmed(at_a)
    b.wait_confirmed(at_b)
    time.sleep(seconds)
    a.hangup()
    a.wait_disconnected(at_a)
    b.wait_disconnected(at_b)


def two_way(request, a: Phone, b: Phone, min_seconds: float = 2):
    """Each side heard the other's tone (and not only its own)."""
    a_hears = heard(a.rec, b.tone, min_seconds)
    b_hears = heard(b.rec, a.tone, min_seconds)
    note(
        request,
        f"{a.number} heard {b.tone} Hz {a_hears:.1f}s; {b.number} heard {a.tone} Hz {b_hears:.1f}s",
    )


# ------------------------------------------------------------------------------- item 1
@pytest.mark.item(1)
def test_register(request, pw, admin):
    """Registration of a phone; the panel shows it registered"""
    with phone(pw, "1900") as p:
        status = lib.wait_for(
            lambda: next(
                (
                    e
                    for e in admin.get("/status/extensions")["items"]
                    if e["number"] == "1900" and e["state"] == "online" and e["contacts"]
                ),
                None,
            ),
            15,
            what="1900 online in /status/extensions",
        )
        note(
            request, "panel: online, " + json.dumps(status["contacts"][0], ensure_ascii=False)[:120]
        )
        assert p.proc is not None


@pytest.mark.item(1)
def test_wrong_password(request):
    """A wrong password is refused"""
    p = Phone("1900", "Wrong-Password-123456")
    p.start(wait_registered=False)
    try:
        line = p.wait_log(r"registration failed|status=40[13]|Unauthorized|Forbidden", 15)
        assert "200 (OK)" not in p.text()
        note(request, line.strip()[-80:])
    finally:
        p.stop()


@pytest.mark.item(1)
def test_echo_600(request, pw):
    """Echo test 600: the phone hears its own voice back"""
    with phone(pw, "1900") as p:
        at = p.call("600")
        p.wait_confirmed(at)
        time.sleep(32)  # the demo-echotest prompt is 22 s long, then the echo
        p.hangup()
        p.wait_disconnected(at)
    secs = heard(p.rec, TONE_PHONE, 2)
    note(request, f"own tone back {secs:.1f}s")
    record_call(src="1900", dst="600", direction="internal", result="service")


@pytest.mark.item(1)
def test_wrong_number(request, pw):
    """A number that does not exist: a message (not answered), then the call ends with 404"""
    with phone(pw, "1900") as p:
        at = p.call("1998")
        line = p.wait_disconnected(at, 20)
        early = [x for x in p.log[at:] if "SIP/2.0 183" in x or "EARLY" in x]
        assert early, "no message before the call ended"
        assert not any("CONFIRMED" in x for x in p.log[at:]), "the call was answered"
    assert "404" in line or any("404" in x for x in p.log[at:]), line
    note(request, "early media, then 404")
    record_call(src="1900", dst="1998", direction="internal", result="invalid")


@pytest.mark.item(1)
def test_internal_call(request, pw):
    """Internal call 1900 -> 1901 with two-way audio"""
    with phone(pw, "1900") as a, phone(pw, "1901", tone=TONE_PEER) as b:
        talk(a, b, 5)
    two_way(request, a, b)
    record_call(src="1900", dst="1901", direction="internal", result="answered")


@pytest.mark.item(1)
@pytest.mark.parametrize("codec", ["G722", "PCMA"])
def test_codec_call(request, pw, codec):
    """Internal call 1900 -> 1901 with only G722, then only PCMA: the codec is used, two-way audio"""
    with (
        phone(pw, "1900", codec=codec, name=f"1900-{codec}") as a,
        phone(pw, "1901", tone=TONE_PEER, codec=codec, name=f"1901-{codec}") as b,
    ):
        talk(a, b, 5)
        used = [
            p.number
            for p in (a, b)
            if any(re.search(rf"audio updated, stream #0: {codec}\b", line) for line in p.log)
        ]
    assert used == ["1900", "1901"], f"{codec} used by {used or 'neither phone'}"
    two_way(request, a, b)
    note(request, f"both phones used {codec}")
    record_call(src="1900", dst="1901", direction="internal", result="answered")


@pytest.mark.item(1)
def test_transfer(request, pw):
    """Blind transfer: 1900 calls 1901, 1901 transfers to 1902; 1900 and 1902 talk"""
    with (
        phone(pw, "1900") as a,
        phone(pw, "1901", tone=TONE_PEER) as b,
        phone(pw, "1902", tone=1800, name="1902-t") as c,
    ):
        at_b = b.mark()
        at_c = c.mark()
        at_a = a.call("1901")
        a.wait_confirmed(at_a)
        b.wait_confirmed(at_b)
        time.sleep(2)
        b.transfer("1902")
        c.wait_confirmed(at_c, 15)
        b.wait_disconnected(at_b, 15)
        time.sleep(5)
        a.hangup()
        c.wait_disconnected(at_c)
    heard(c.rec, TONE_PHONE, 2)
    heard(a.rec, 1800, 2)
    note(request, "1902 heard 1900 and 1900 heard 1902 after the transfer")
    # Call records show the transferred call once, with the final party (1902).
    record_call(src="1900", dst="1902", direction="internal", result="answered")


@pytest.mark.item(1)
def test_hold(request, pw):
    """Hold: the other side stops hearing the phone, and hears it again after resume"""
    with phone(pw, "1900") as a, phone(pw, "1901", tone=TONE_PEER) as b:
        at_b = b.mark()
        at_a = a.call("1901")
        a.wait_confirmed(at_a)
        b.wait_confirmed(at_b)
        t0 = time.monotonic()
        time.sleep(4)
        t_hold = time.monotonic() - t0
        a.hold()
        time.sleep(5)
        t_resume = time.monotonic() - t0
        a.unhold()
        time.sleep(5)
        a.hangup()
        a.wait_disconnected(at_a)
    windows = lib.tone_seconds(b.rec, TONE_PHONE)
    w = 0.5
    # The recording may start before the call: count from the first window with the tone.
    first = next((i for i, x in enumerate(windows) if x), 0) * w

    def share(start, end):
        part = windows[int((first + start) / w) : int((first + end) / w)]
        return sum(part) / max(1, len(part))

    before, during, after = (
        share(1, t_hold - 0.5),
        share(t_hold + 1.5, t_resume - 0.5),
        share(t_resume + 2, t_resume + 4.5),
    )
    note(request, f"1901 heard 1900: before {before:.0%}, on hold {during:.0%}, after {after:.0%}")
    assert before > 0.6, "no audio before hold"
    assert during < 0.2, "audio went on during hold"
    assert after > 0.6, "no audio after resume"
    record_call(src="1900", dst="1901", direction="internal", result="answered")


# ------------------------------------------------------------------------------- item 2
@pytest.mark.item(2)
def test_outbound_trunk(request, pw):
    """Outbound call over the test trunk: number and two-way audio at the simulator"""
    number = "02188887777"
    with phone(pw, "1903") as p:
        at = p.call(PREFIX + number)
        p.wait_confirmed(at)
        p.wait_disconnected(at, 20)  # the simulator hangs up after 8 s
    line = next((x for x in lib.sim_log() if x.startswith(f"IN {number} ")), None)
    assert line, f"the simulator did not get {number}"
    heard(p.rec, TONE_SIM, 2)
    heard(lib.SHARED / f"out-{number}.wav", TONE_PHONE, 2)
    note(request, f"simulator got '{' '.join(line.split()[:3])}', audio both ways")
    record_call(src="1903", dst=number, direction="outbound", result="answered")


def _originate(sim, did: str, tag: str, dtmf: str = "", pre: float = 1, talk: float = 6):
    variables = [f"TAG={tag}", f"PRE={pre}", f"TALK={talk}"]
    if dtmf:
        variables.append(f"DTMF={dtmf}")
    r = sim.action(
        "Originate",
        Channel=f"Local/{did}@sim-out/n",
        Context="sim-talk",
        Exten="s",
        Priority="1",
        Timeout="30000",
        Async="true",
        Variable=variables,
    )
    assert r.get("Response") == "Success", r


@pytest.mark.item(2)
def test_inbound_trunk(request, pw, sim):
    """Inbound call from the trunk to a number routed to 1901, two-way audio"""
    with phone(pw, "1901", tone=TONE_PEER) as b:
        at = b.mark()
        _originate(sim, DID_EXT, "inbound", talk=6)
        b.wait_confirmed(at, 20)
        b.wait_disconnected(at, 20)
    heard(b.rec, TONE_SIM, 2)
    heard(lib.SHARED / "in-inbound.wav", TONE_PEER, 2)
    caller = next((ln for ln in b.log if "09120001234" in ln), "")
    note(
        request,
        "audio both ways; caller ID "
        + ("09120001234 shown" if caller else "not seen in the phone log"),
    )
    record_call(src="09120001234", dst=DID_EXT, direction="inbound", result="answered")


@pytest.mark.item(2)
def test_international_closed(request, pw):
    """An international number is refused for an extension with the default (national) permission"""
    number = "0044201234567"
    with phone(pw, "1903") as p:
        at = p.call(PREFIX + number)
        p.wait_disconnected(at, 15)
    assert not any(x.startswith(f"IN {number} ") for x in lib.sim_log()), "reached the provider"
    note(request, "call ended by the PBX; the simulator got nothing")
    record_call(src="1903", dst=number, direction="outbound", result="denied")


@pytest.mark.item(2)
def test_internal_only_permission(request, pw):
    """An extension allowed internal calls only cannot call out"""
    number = "02188886666"
    with phone(pw, INTERNAL_ONLY_EXT) as p:
        at = p.call(PREFIX + number)
        p.wait_disconnected(at, 15)
    assert not any(x.startswith(f"IN {number} ") for x in lib.sim_log()), "reached the provider"
    record_call(src=INTERNAL_ONLY_EXT, dst=number, direction="outbound", result="denied")


@pytest.mark.item(2)
def test_mobile_allowed(request, pw):
    """A mobile number is allowed with the national permission"""
    number = "09121112233"
    with phone(pw, "1903") as p:
        at = p.call(PREFIX + number)
        p.wait_confirmed(at)
        p.wait_disconnected(at, 20)
    assert any(x.startswith(f"IN {number} ") for x in lib.sim_log())
    record_call(src="1903", dst=number, direction="outbound", result="answered")


# ------------------------------------------------------------------------------- item 3
@pytest.mark.item(3)
def test_menu_key(request, pw, sim):
    """Voice menu from the trunk: key 1 goes to 1901, two-way audio"""
    with phone(pw, "1901", tone=TONE_PEER) as b:
        at = b.mark()
        _originate(sim, DID_MENU, "menu1", dtmf="1", pre=2, talk=6)
        b.wait_confirmed(at, 25)
        b.wait_disconnected(at, 25)
    heard(b.rec, TONE_SIM, 2)
    heard(lib.SHARED / "in-menu1.wav", TONE_PEER, 2)
    record_call(src="09120001234", dst=DID_MENU, direction="inbound", result="answered", menu=MENU)


@pytest.mark.item(3)
def test_menu_direct_dial(request, pw, sim):
    """Voice menu: dialing an extension number directly (1911)"""
    with phone(pw, "1911", tone=TONE_PEER) as b:
        at = b.mark()
        _originate(sim, DID_MENU, "menu-dd", dtmf="1911", pre=2, talk=5)
        b.wait_confirmed(at, 25)
        b.wait_disconnected(at, 25)
    heard(lib.SHARED / "in-menu-dd.wav", TONE_PEER, 1.5)
    record_call(src="09120001234", dst=DID_MENU, direction="inbound", result="answered", menu=MENU)


@pytest.mark.item(3)
def test_menu_from_phone(request, pw):
    """Voice menu from an internal phone: key 2 goes to the ring group"""
    with phone(pw, "1912") as a, phone(pw, "1902", tone=TONE_PEER) as b:
        at_b = b.mark()
        at_a = a.call(MENU)
        a.wait_confirmed(at_a)
        time.sleep(2)
        a.dtmf("2")
        b.wait_confirmed(at_b, 20)
        time.sleep(4)
        a.hangup()
        a.wait_disconnected(at_a)
    heard(b.rec, TONE_PHONE, 1.5)
    record_call(src="1912", dst=MENU, direction="internal", result="answered", menu=MENU)


@pytest.mark.item(3)
@pytest.mark.parametrize(
    ("did", "expect", "other"), [(DID_OPEN, "1909", "1910"), (DID_CLOSED, "1910", "1909")]
)
def test_office_hours(request, pw, sim, did, expect, other):
    """Office hours: open goes to 1909, closed (holiday) to 1910"""
    with phone(pw, expect, tone=TONE_PEER) as yes, phone(pw, other, tone=TONE_PEER) as no:
        at_yes, at_no = yes.mark(), no.mark()
        _originate(sim, did, f"hours-{did}", talk=4)
        yes.wait_confirmed(at_yes, 20)
        yes.wait_disconnected(at_yes, 20)
        assert not any("CONFIRMED" in ln for ln in no.log[at_no:]), f"{other} answered"
    note(request, f"{did} -> {expect}")
    record_call(src="09120001234", dst=did, direction="inbound", result="answered")


# ------------------------------------------------------------------------------- item 4
@pytest.mark.item(4)
def test_ring_group_ringall(request, pw):
    """Ring group (ring all): both members ring, the first to answer talks"""
    with (
        phone(pw, "1913") as a,
        phone(pw, "1902", tone=TONE_PEER, auto_answer=None) as m1,
        phone(pw, "1903", tone=TONE_PEER) as m2,
    ):
        at_m1 = m1.mark()
        at_m2 = m2.mark()
        at_a = a.call(GROUP_RINGALL)
        m1.wait_log(RINGING, 10, at_m1)
        m2.wait_confirmed(at_m2, 15)
        a.wait_confirmed(at_a)
        time.sleep(4)
        a.hangup()
        a.wait_disconnected(at_a)
    heard(a.rec, TONE_PEER, 1.5)
    note(request, "1902 rang, 1903 answered")
    record_call(src="1913", dst=GROUP_RINGALL, direction="internal", result="answered")


@pytest.mark.item(4)
def test_ring_group_hunt(request, pw):
    """Ring group (one after another): first member does not answer, the second does"""
    with (
        phone(pw, "1913") as a,
        phone(pw, "1904", tone=TONE_PEER, auto_answer=None) as m1,
        phone(pw, "1905", tone=TONE_PEER) as m2,
    ):
        at_m1 = m1.mark()
        at_m2 = m2.mark()
        at_a = a.call(GROUP_HUNT)
        m1.wait_log(RINGING, 10, at_m1)
        m2.wait_confirmed(at_m2, 20)
        a.wait_confirmed(at_a)
        time.sleep(3)
        a.hangup()
        a.wait_disconnected(at_a)
    heard(m2.rec, TONE_PHONE, 1)
    record_call(src="1913", dst=GROUP_HUNT, direction="internal", result="answered")


@pytest.mark.item(4)
def test_queue(request, pw):
    """Queue: a member answers and talks to the caller"""
    with phone(pw, "1914") as a, phone(pw, "1906", tone=TONE_PEER) as m:
        at_m = m.mark()
        at_a = a.call(QUEUE)
        a.wait_confirmed(at_a)
        m.wait_confirmed(at_m, 20)
        time.sleep(4)
        a.hangup()
        a.wait_disconnected(at_a)
    heard(m.rec, TONE_PHONE, 1.5)
    heard(a.rec, TONE_PEER, 1.5)
    record_call(src="1914", dst=QUEUE, direction="internal", result="answered")


@pytest.mark.item(4)
def test_queue_waits(request, pw, admin):
    """Queue: the member lets it ring, then answers: the call is answered, the dashboard shows it"""

    def live() -> dict:
        calls = admin.get("/status/calls")["items"]
        return next((c for c in calls if c["caller"]["number"] == "1914"), {})

    with phone(pw, "1914") as a, phone(pw, "1906", auto_answer=None, tone=TONE_PEER) as m:
        at_m = m.mark()
        at_a = a.call(QUEUE)
        a.wait_confirmed(at_a)
        m.wait_log(RINGING, 10, at_m)
        call = lib.wait_for(
            lambda: (c := live()).get("state") == "waiting" and c, 12, 1, "the waiting call"
        )
        assert call["place"]["number"] == QUEUE
        assert "1906" in [p["number"] for p in call["ringing"]]
        m.answer()
        m.wait_confirmed(at_m)
        lib.wait_for(lambda: live().get("state") == "talking", 12, 1, "talking on the dashboard")
        assert live()["other"]["number"] == "1906"
        a.hangup()
        a.wait_disconnected(at_a)
    record_call(src="1914", dst=QUEUE, direction="internal", result="answered")


@pytest.mark.item(4)
def test_queue_hangup(request, pw):
    """Queue: the caller hangs up while waiting: not answered, although the queue took the call"""
    with phone(pw, "1912") as a, phone(pw, "1906", auto_answer=None) as m:
        at_m = m.mark()
        at_a = a.call(QUEUE)
        a.wait_confirmed(at_a)
        m.wait_log(RINGING, 10, at_m)
        time.sleep(3)
        a.hangup()
        a.wait_disconnected(at_a)
    record_call(src="1912", dst=QUEUE, direction="internal", result="no-answer")


@pytest.mark.item(4)
def test_menu_hangup(request, pw):
    """Voice menu: the caller hangs up in the menu: not answered, although the menu took the call"""
    with phone(pw, "1916") as a:
        at_a = a.call(MENU)
        a.wait_confirmed(at_a)
        time.sleep(2)
        a.hangup()
        a.wait_disconnected(at_a)
    record_call(src="1916", dst=MENU, direction="internal", result="no-answer")


@pytest.mark.item(4)
def test_menu_then_no_answer(request, pw):
    """Voice menu, key 1, but 1901 does not pick up before the caller hangs up: not answered"""
    with phone(pw, "1900") as a, phone(pw, "1901", auto_answer=None) as b:
        at_b = b.mark()
        at_a = a.call(MENU)
        a.wait_confirmed(at_a)
        time.sleep(1)
        a.dtmf("1")
        b.wait_log(RINGING, 15, at_b)
        time.sleep(3)
        a.hangup()
        a.wait_disconnected(at_a)
    record_call(src="1900", dst="1901", direction="internal", result="no-answer")  # through the menu


@pytest.mark.item(4)
def test_voicemail_and_star97(request, pw, admin):
    """Voicemail: an unanswered call leaves a message; *97 plays it to the box's own phone"""
    before = len(admin.get(f"/voicemail/{VOICEMAIL_EXT}/messages"))
    with phone(pw, "1915", tone=1800) as a, phone(pw, VOICEMAIL_EXT, auto_answer=None) as box:
        at_box = box.mark()
        at = a.call(VOICEMAIL_EXT)
        box.wait_log(RINGING, 10, at_box)
        a.wait_confirmed(at, 45)  # voicemail answers after the ring time
        time.sleep(20)  # greeting + beep, then the message (the 1800 Hz tone)
        a.hangup()
        a.wait_disconnected(at)
    msgs = lib.wait_for(
        lambda: (m := admin.get(f"/voicemail/{VOICEMAIL_EXT}/messages")) and len(m) > before and m,
        15,
        what="a new voicemail message",
    )
    assert msgs[0]["caller_number"] == "1915", msgs[0]
    record_call(src="1915", dst=VOICEMAIL_EXT, direction="internal", result="voicemail")
    # *97 from the box's own phone: PIN, then the message (it holds the 1800 Hz tone).
    with phone(pw, VOICEMAIL_EXT) as box:
        at = box.call("*97")
        box.wait_confirmed(at)
        time.sleep(3)
        box.dtmf(VOICEMAIL_PIN + "#")
        time.sleep(4)
        box.dtmf("1")  # listen to the new messages
        time.sleep(14)
        box.hangup()
        box.wait_disconnected(at)
    secs = heard(box.rec, 1800, 1)
    note(
        request,
        f"message {msgs[0]['duration_seconds']}s from 1915; *97 played it ({secs:.1f}s of the tone)",
    )
    record_call(src=VOICEMAIL_EXT, dst="*97", direction="internal", result="service")


@pytest.mark.item(4)
def test_star97_other_phone(request, pw):
    """*97 does not open a mailbox for a phone without one"""
    with phone(pw, "1916") as p:
        at = p.call("*97")
        p.wait_log(r"CONFIRMED|DISCONN", 10, at)
        p.wait_disconnected(at, 15)
        dur = time.monotonic() - p.started
    note(request, f"call ended after {dur:.0f}s")
    record_call(src="1916", dst="*97", direction="internal", result=None)

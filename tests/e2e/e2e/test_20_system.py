"""Call records, the Cisco 79xx path (TFTP + registration from a random port), 20 calls at
once, and the state after the containers restarted. Plan items 5-8."""

from __future__ import annotations

import os
import random
import re
import socket
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import requests

from e2e import lib
from e2e.conftest import CALLS, EXTENSIONS, note, record_call
from e2e.lib import TONE_PHONE, Phone, heard

pytestmark = pytest.mark.usefixtures("data")


# ------------------------------------------------------------------------------- item 6
@pytest.mark.item(6)
def test_cisco_tftp(request, pw, admin, ami):
    """Cisco 79xx: TFTP file only while open, registration from a random port, file closes"""
    number, mac = "1919", f"001EBE{random.getrandbits(24):06X}"
    admin.post(
        "/phones", {"mac": mac, "vendor": "cisco-79xx", "model": "7962", "extension": number}
    )
    # The PBX turns off force_rport for this extension at the next apply (debounced after a
    # change; a real phone boots for minutes). Apply now instead of waiting.
    admin.apply()
    try:
        name = f"SEP{mac}.cnf.xml"
        content, err = lib.tftp_get(name)
        assert content is None, "file served while closed"
        common, err2 = lib.tftp_get("XMLDefault.cnf.xml")
        assert (common and b"<Default>" in common) or common, f"common file: {err2}"
        admin.post(f"/phones/{mac.lower()}/tftp")
        content, err = lib.tftp_get(name)
        assert content, f"open file not served: {err}"
        assert pw[number].encode() in content, "password not in the phone file"
        cisco = lib.CiscoSim(number, pw[number], 5070)
        try:
            where = cisco.register()
            assert where == "named", f"answer went to the {where} port"
            # The prov watcher closes the window within ~5 s of the registration.
            lib.wait_for(
                lambda: not admin.get(f"/phones/{mac.lower()}/tftp")["open"], 20, 1, "window closed"
            )
            content, err = lib.tftp_get(name)
            assert content is None, "file served after registration"
            # A call to the extension reaches the port the phone named.
            with Phone("1900", pw["1900"]) as a:
                at = a.call(number)
                lib.wait_for(lambda: cisco.invites, 15, 0.2, "INVITE at the phone")
                a.wait_disconnected(at, 20)
            assert cisco.invites[0].startswith("named:"), cisco.invites[0]
        finally:
            cisco.close()
        note(
            request,
            "closed: refused; open: served with password; REGISTER answered on 5070; closed after registering; INVITE reached 5070",
        )
        record_call(src="1900", dst=number, direction="internal", result="busy")
    finally:
        admin.delete(f"/phones/{mac.lower()}")


@pytest.mark.item(6)
def test_cisco_7940_start(request, pw, admin, ami):
    """Cisco 7940: the order of a real start (its file again with "./"), then registration"""
    number, mac = "1919", f"001EBE{random.getrandbits(24):06X}"
    own = f"SIP{mac}.cnf"
    admin.post(
        "/phones", {"mac": mac, "vendor": "cisco-79xx", "model": "7940", "extension": number}
    )
    admin.apply()  # see test_cisco_tftp
    try:
        assert lib.tftp_get(f"./{own}")[0] is None, "file served while closed"
        admin.post(f"/phones/{mac.lower()}/tftp")
        # As a phone with P0S3-8-12-00 asked: first the loader, then the SIP application.
        for name in ("SIPDefault.cnf", own, "SIPDefault.cnf", f"./{own}", "dialplan.xml"):
            content, err = lib.tftp_get(name)
            assert content, f"{name} not served: {err}"
            if name == f"./{own}":
                settings = dict(re.findall(r'^(\w+): "?([^"\n]*)"?$', content.decode(), re.M))
        assert lib.tftp_get("RINGLIST.DAT")[0] is None  # optional, not there
        for name in (f"../{own}", f"/{own}", f"././{own}", f"x/{own}", f"./../{own}"):
            assert lib.tftp_get(name)[0] is None, f"{name} served"
        assert settings["outbound_proxy"] == "" and settings["line2_name"] == "UNPROVISIONED"
        # Registers with what the second file says, not with what the test knows.
        assert settings["line1_authname"] == number
        assert settings["line1_password"] == pw[number], "another password in the file"
        cisco = lib.CiscoSim(settings["line1_name"], settings["line1_password"], 5070)
        try:
            where = cisco.register()
            assert where == "named", f"answer went to the {where} port"
            lib.wait_for(
                lambda: not admin.get(f"/phones/{mac.lower()}/tftp")["open"], 20, 1, "window closed"
            )
            assert lib.tftp_get(f"./{own}")[0] is None, "file served after registration"
        finally:
            cisco.close()
        note(
            request,
            "SIPDefault, own file, SIPDefault, ./own file, dialplan served; other paths refused; "
            "registered with the settings of the ./ file; closed after registering",
        )
    finally:
        admin.delete(f"/phones/{mac.lower()}")


@pytest.mark.item(6)
def test_grandstream_fetches_twice(request, pw, admin):
    """Grandstream: settings over HTTP twice in a row, the second time with its own P237"""
    number, mac = "1918", f"c074ad{random.getrandbits(24):06x}"
    admin.post(
        "/phones", {"mac": mac, "vendor": "grandstream", "model": "GXP1625", "extension": number}
    )
    try:

        def fetch(path: str) -> requests.Response:
            agent = {"User-Agent": f"Grandstream Model HW GXP1625 SW 1.0.7.81 DevId {mac}"}
            return requests.get(f"http://{path}/cfg{mac}.xml", headers=agent, timeout=5)

        def p237(answer: requests.Response) -> str:
            assert answer.status_code == 200, answer.status_code
            assert f"<P34>{pw[number]}</P34>" in answer.text, "password not in the file"
            return re.search(r"<P237>(.*)</P237>", answer.text).group(1)

        link = admin.get(f"/phones/{mac}/provisioning")["url"].removeprefix("http://")
        first = p237(fetch(link))
        assert first == p237(fetch(first)) == link, "the phone would keep another link"
        assert p237(fetch(f"{first}/")) == link  # a phone that still has the old P237
        assert fetch(f"{first}//").status_code == 404

        # Asks at every start; the firmware server is the PBX, which has none.
        text = fetch(link).text
        assert "<P238>0</P238>" in text
        firmware = re.search(r"<P192>(.*)</P192>", text).group(1)
        assert firmware == link.split("/")[0] + "/fw"
        assert requests.get(f"http://{firmware}/gxp1600fw.bin", timeout=5).status_code == 404

        # The password of its web page: in the next file, then known as fetched; removed again.
        body = {"vendor": "grandstream", "model": "GXP1625", "extension": number}
        web = admin.post("/settings/phones/web-password/generate")["password"]
        state = admin.put(f"/phones/{mac}", {**body, "web_password": web})["web_password"]
        assert state["source"] == "phone" and not state["fetched"]
        assert web not in admin.get(f"/phones/{mac}/config")["content"], "not hidden in the panel"
        assert f"<P2>{web}</P2>" in fetch(link).text, "web password not in the file"
        state = next(p for p in admin.get("/phones") if p["mac"] == mac)["web_password"]
        assert state["fetched"]
        admin.put(f"/phones/{mac}", {**body, "web_password": ""})
        assert web not in fetch(link).text
        note(
            request,
            "fetched with the panel's link, its P237 and the old P237 (//); web password served",
        )
    finally:
        admin.delete(f"/phones/{mac}")


def _rings(caller: Phone, number: str, *phones: lib.CiscoSim) -> list[bool]:
    """Calls the number; which of the phones got the call."""
    before = [len(p.invites) for p in phones]
    at = caller.call(number)
    caller.wait_disconnected(at, 20)
    return [len(p.invites) > n for p, n in zip(phones, before, strict=True)]


def _update(admin, mac: str) -> dict:
    return admin.get(f"/phones/{mac}/update")


def _contacts(ami, number: str, agent: str) -> int:
    """Registrations of an extension by phones with this User-Agent."""
    events = ami.events("PJSIPShowContacts", "ContactListComplete")
    return sum(
        e.get("ObjectName", "").startswith(f"{number};") and e.get("UserAgent") == agent
        for e in events
    )


@pytest.mark.item(6)
@pytest.mark.parametrize("method", ["INVITE", "MESSAGE", "REGISTER"])
def test_notify_endpoint_lets_nobody_in(method):
    """The endpoint that sends "fetch your settings" has no password: nobody gets in as it"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((lib.PBX, 0))
        sock.settimeout(5)
        me = f"{lib.PBX}:{sock.getsockname()[1]}"
        to = "rpbx-notify" if method == "REGISTER" else "600"
        sock.sendto(
            (
                f"{method} sip:{to}@{lib.PBX} SIP/2.0\r\n"
                f"Via: SIP/2.0/UDP {me};branch=z9hG4bK{random.getrandbits(40):x}\r\n"
                f"Max-Forwards: 70\r\nFrom: <sip:rpbx-notify@{lib.PBX}>;tag=1\r\n"
                f"To: <sip:{to}@{lib.PBX}>\r\nCall-ID: {random.getrandbits(48):x}@e2e\r\n"
                f"CSeq: 1 {method}\r\nContact: <sip:rpbx-notify@{me}>\r\n"
                "Content-Length: 0\r\n\r\n"
            ).encode(),
            (lib.PBX, 5060),
        )
        assert sock.recv(65535).startswith(b"SIP/2.0 401 ")


@pytest.mark.item(6)
def test_cisco_7940_new_extension(request, pw, admin, ami):
    """Cisco 7940 gets another extension: told by the panel, fetches, registers with the new one"""
    a, b, mac = "1919", "1918", f"001ebe{random.getrandbits(24):06x}"
    own, agent = f"./SIP{mac.upper()}.cnf", "Cisco-CP7940G/8.0"
    body = {"vendor": "cisco-79xx", "model": "7940"}

    def start() -> lib.CiscoSim:
        """What the phone does when it starts: it knows nothing but its file."""
        content, err = lib.tftp_get(own)
        assert content, f"own file not served: {err}"
        file = dict(re.findall(r'^(\w+): "?([^"\n]*)"?$', content.decode(), re.M))
        phone = lib.CiscoSim(file["line1_authname"], file["line1_password"], 5070, agent)
        phone.register()
        return phone

    admin.post("/phones", {"mac": mac, **body, "extension": a})
    admin.apply()
    sims: list[lib.CiscoSim] = []
    try:
        admin.post(f"/phones/{mac}/tftp")
        phone = start()
        sims.append(phone)
        assert _update(admin, mac)["settings_state"] == "current"

        admin.put(f"/phones/{mac}", {**body, "extension": b})
        admin.apply()
        with Phone("1900", pw["1900"]) as caller:
            # It did not restart: still its old extension, and the panel says so.
            state = _update(admin, mac)
            assert (state["settings_state"], state["registered"]) == ("old", [a]), state
            assert _rings(caller, a, phone) == [True]
            # It registers again meanwhile: the answer still goes to its own port.
            assert phone.register() == "named"

            # Not during a call.
            phone.rings = True
            before = len(phone.invites)
            at = caller.call(a)
            lib.wait_for(lambda: len(phone.invites) > before, 10, 0.2, "the phone rings")
            lib.wait_for(lambda: _update(admin, mac)["send"] == "in_call", 10, 0.3, "in a call")
            admin.call("POST", f"/phones/{mac}/update", ok=(409,))
            caller.hangup()
            caller.wait_disconnected(at, 10)
            lib.wait_for(lambda: _update(admin, mac)["send"] == "ready", 10, 0.3, "call ended")
            assert phone.notifies == []
            assert lib.tftp_get("syncinfo.xml")[0] is None

            # Told to fetch: only this phone, not another device of its old extension.
            other = lib.CiscoSim(a, pw[a], 5071, "Other/1.0")
            sims.append(other)
            other.register()
            admin.post(f"/phones/{mac}/update")
            lib.wait_for(lambda: phone.notifies, 10, 0.2, "NOTIFY at the phone")
            assert phone.notifies == ["check-sync"] and other.notifies == []
            sync, err = lib.tftp_get("syncinfo.xml")
            assert sync and re.fullmatch(rb'<IMAGE VERSION="\*" SYNC="\w+"/>\n', sync), err
            assert _update(admin, mac)["result"] == "waiting"

            # It restarts: does not sign off, fetches, registers with the new one.
            sims.remove(phone)
            phone.close(unregister=False)
            phone = start()
            sims.append(phone)
            assert phone.user == b, "the file still has the old extension"
            lib.wait_for(lambda: _contacts(ami, a, agent) == 0, 20, 0.5, "old registration ended")
            assert _contacts(ami, a, other.agent) == 1, "another device lost its registration"
            state = _update(admin, mac)
            assert (state["settings_state"], state["result"]) == ("current", "fetched"), state
            assert state["registered"] == [b], state
            assert _rings(caller, b, phone, other) == [True, False]
            assert _rings(caller, a, phone, other) == [False, True]
        # The old extension is free for another phone.
        free = f"001ebe{random.getrandbits(24):06x}"
        admin.post("/phones", {"mac": free, **body, "extension": a})
        admin.delete(f"/phones/{free}")
        note(request, "told once, refused in a call; old registration ended, other device kept its own")
    finally:
        for sim in sims:
            sim.close()
        admin.delete(f"/phones/{mac}")


@pytest.mark.item(6)
def test_grandstream_new_extension(request, pw, admin, ami):
    """Grandstream gets another extension: switched off and on, with the same link"""
    a, b, mac = "1918", "1916", f"c074ad{random.getrandbits(24):06x}"
    agent = "Grandstream GXP1625 1.0.7.81"
    body = {"vendor": "grandstream", "model": "GXP1625"}
    admin.post("/phones", {"mac": mac, **body, "extension": a})
    link = admin.get(f"/phones/{mac}/provisioning")["file_url"]

    def start() -> lib.CiscoSim:
        ua = {"User-Agent": f"Grandstream Model HW GXP1625 SW 1.0.7.81 DevId {mac}"}
        answer = requests.get(link, headers=ua, timeout=5)
        assert answer.status_code == 200, answer.status_code
        file = dict(re.findall(r"<(P\d+)>([^<]*)</", answer.text))
        phone = lib.CiscoSim(file["P36"], file["P34"], 5070, agent)
        phone.register()
        return phone

    phone = start()
    try:
        admin.put(f"/phones/{mac}", {**body, "extension": b})
        state = _update(admin, mac)
        assert (state["settings_state"], state["registered"]) == ("old", [a]), state
        with Phone("1900", pw["1900"]) as caller:
            assert _rings(caller, a, phone) == [True]
            phone.close(unregister=False)
            phone = start()
            assert phone.user == b, "the file still has the old extension"
            lib.wait_for(lambda: _contacts(ami, a, agent) == 0, 20, 0.5, "old registration ended")
            state = _update(admin, mac)
            assert (state["settings_state"], state["registered"]) == ("current", [b]), state
            assert _rings(caller, b, phone) == [True]
            assert _rings(caller, a, phone) == [False]
        assert admin.get(f"/phones/{mac}/provisioning")["file_url"] == link
        note(request, "same link; old registration ended after the fetch; calls reach the new one")
    finally:
        phone.close()
        admin.delete(f"/phones/{mac}")


def _accounts(vendor: str, file: str) -> dict[int, tuple[str, str]]:
    """The accounts that are switched on in a phone's settings file: number and password."""
    if vendor == "grandstream":
        p = dict(re.findall(r"<(P\d+)>([^<]*)</", file))
        codes = {1: ("P271", "P36", "P34"), 2: ("P401", "P405", "P406")}
        return {i: (p[user], p[pw]) for i, (on, user, pw) in codes.items() if p.get(on) == "1"}
    p = dict(re.findall(r'^(\w+): "?([^"\n]*)"?$', file, re.M))
    found = {i: (p[f"line{i}_authname"], p[f"line{i}_password"]) for i in (1, 2)}
    return {i: a for i, a in found.items() if a[0] != "UNPROVISIONED"}


@pytest.mark.item(6)
@pytest.mark.parametrize("kind", ["grandstream", "cisco-79xx", "softphone"])
def test_new_extension_with_phone(request, pw, admin, kind):
    """A new extension with its phone in one step: the phone registers and is called"""
    number, mac = "1920", f"{random.getrandbits(48) & 0xFCFFFFFFFFFF:012x}"
    body = {"request_id": str(uuid.uuid4()), "number": number, "display_name": "E2E new"}
    model = {"grandstream": "GXP1625", "cisco-79xx": "7940"}.get(kind)
    if model:
        body["new_phone"] = {"mac": mac, "vendor": kind, "model": model}
    # Outside "try": an extension 1920 that is not from this test is refused and stays.
    made = admin.post("/extensions/setup", body)
    phone = None
    try:
        assert made["extension"]["number"] == number and not made["repeated"]
        assert made["phone"] == (mac if model else None)
        again = admin.post("/extensions/setup", body)
        assert again["repeated"], "the same request made a second one"
        lib.wait_for(
            lambda: admin.get(f"/extensions/{number}/active")["active"], 20, 0.5, "active in Asterisk"
        )
        if kind == "cisco-79xx":
            admin.post(f"/phones/{mac}/tftp")
            content, err = lib.tftp_get(f"SIP{mac.upper()}.cnf")
            assert content, err
            user, password = _accounts(kind, content.decode())[1]
        elif kind == "grandstream":
            link = admin.get(f"/phones/{mac}/provisioning")["file_url"]
            agent = {"User-Agent": f"Grandstream Model HW GXP1625 SW 1.0.7.81 DevId {mac}"}
            user, password = _accounts(kind, requests.get(link, headers=agent, timeout=5).text)[1]
        else:
            url = admin.post(f"/phones/softphone/{number}")["url"]
            file = requests.get(url, headers={"User-Agent": "LinphoneAndroid/5.2"}, timeout=5).text
            user, password = (
                re.search(rf'name="{name}"[^>]*>([^<]*)<', file).group(1)
                for name in ("username", "passwd")
            )
        assert user == number
        phone = lib.CiscoSim(user, password, 5070)
        phone.register()
        with Phone("1900", pw["1900"]) as caller:
            assert _rings(caller, number, phone) == [True]
        note(request, "made once; registered with the settings it got; a call rings")
    finally:
        if phone:
            phone.close()
        if model:
            admin.delete(f"/phones/{mac}")
        admin.delete(f"/extensions/{number}")


@pytest.mark.item(6)
@pytest.mark.parametrize("vendor", ["cisco-79xx", "grandstream"])
def test_two_extensions_on_one_phone(request, pw, admin, ami, vendor):
    """Two extensions on a GXP1625 and a 7940: both register, call and are called; one is removed"""
    a, b = "1919", "1916"
    cisco = vendor == "cisco-79xx"
    mac = f"{'001ebe' if cisco else 'c074ad'}{random.getrandbits(24):06x}"
    agent = "Cisco-CP7940G/8.0" if cisco else "Grandstream GXP1625 1.0.7.81"
    body = {"vendor": vendor, "model": "7940" if cisco else "GXP1625"}
    admin.post("/phones", {"mac": mac, **body, "accounts": [a, b]})
    admin.apply()
    link = admin.get(f"/phones/{mac}/provisioning")["file_url"]

    def fetch() -> dict[int, tuple[str, str]]:
        if cisco:
            content, err = lib.tftp_get(f"./SIP{mac.upper()}.cnf")
            assert content, f"own file not served: {err}"
            return _accounts(vendor, content.decode())
        ua = {"User-Agent": f"Grandstream Model HW GXP1625 SW 1.0.7.81 DevId {mac}"}
        answer = requests.get(link, headers=ua, timeout=5)
        assert answer.status_code == 200, answer.status_code
        return _accounts(vendor, answer.text)

    sims: list[lib.CiscoSim] = []
    try:
        if cisco:
            admin.post(f"/phones/{mac}/tftp")
        given = fetch()
        assert {i: n for i, (n, _) in given.items()} == {1: a, 2: b}
        sims = [lib.CiscoSim(*given[i], 5068 + 2 * i, agent) for i in (1, 2)]
        where = sims[0].register()
        if cisco:
            assert where == "named"
            lib.wait_for(
                lambda: admin.get(f"/phones/{mac}/tftp")["missing"] == [b], 15, 0.5, "one missing"
            )
            time.sleep(6)  # longer than rpbx_prov looks again
            assert admin.get(f"/phones/{mac}/tftp")["open"], "closed after the first of two"
        assert sims[1].register() == where
        if cisco:
            lib.wait_for(
                lambda: not admin.get(f"/phones/{mac}/tftp")["open"], 15, 0.5, "file closed"
            )
        state = _update(admin, mac)
        assert (state["settings_state"], state["registered"]) == ("current", [a, b]), state

        with Phone("1900", pw["1900"]) as peer:
            assert _rings(peer, a, *sims) == [True, False]
            assert _rings(peer, b, *sims) == [False, True]
            # A call on one does not make the other busy.
            sims[0].rings = True
            before = len(sims[0].invites)
            at = peer.call(a)
            lib.wait_for(lambda: len(sims[0].invites) > before, 10, 0.2, "account 1 rings")
            with Phone("1901", pw["1901"]) as second:
                assert _rings(second, b, *sims) == [False, True]
            peer.hangup()
            peer.wait_disconnected(at, 10)

            # One is removed: off in the next file, and its registration ends.
            admin.put(f"/phones/{mac}", {**body, "accounts": [a]})
            admin.apply()
            if cisco:
                admin.post(f"/phones/{mac}/tftp")
            assert {i: n for i, (n, _) in fetch().items()} == {1: a}
            lib.wait_for(lambda: _contacts(ami, b, agent) == 0, 20, 0.5, "account 2 ended")
            assert _contacts(ami, a, agent) == 1
            assert _update(admin, mac)["registered"] == [a]
            while sims:
                sims.pop().close()

            # Each calls with its own number.
            for number, password in given.values():
                with Phone(number, password) as caller:
                    seen = peer.mark()
                    at = caller.call("1900")
                    caller.wait_confirmed(at)
                    peer.wait_log(rf"From:.*sip:{number}@", 10, seen)
                    caller.hangup()
                    caller.wait_disconnected(at)
        note(request, "both register, ring alone and call with their own number; removed one ended")
    finally:
        for sim in sims:
            sim.close()
        admin.delete(f"/phones/{mac}")


# ------------------------------------------------------------------------------- item 7
@pytest.mark.item(7)
def test_20_calls(request, pw):
    """20 calls at once (echo test 600) with audio, CPU and memory of Asterisk"""
    phones = [Phone(n, pw[n], tone=TONE_PHONE, name=f"{n}-load") for n in EXTENSIONS]
    started = []
    t_start = time.time()
    try:
        for p in phones:
            p.start()
            started.append(p)
        marks = [p.call("600") for p in phones]
        for p, at in zip(phones, marks, strict=True):
            p.wait_confirmed(at, 20)
        t_up = time.time()
        time.sleep(20)
        for p in phones:
            p.hangup()
        for p, at in zip(phones, marks, strict=True):
            p.wait_disconnected(at)
        t_end = time.time()
    finally:
        for p in started:
            p.stop()
    ok = 0
    for p in phones:
        try:
            heard(p.rec, TONE_PHONE, 2)
            ok += 1
        except AssertionError:
            pass
    stats = _stats(t_up, t_end)
    note(
        request,
        f"{ok}/20 heard their echo; asterisk during the calls: CPU avg {stats['cpu_avg']:.1f}% "
        f"max {stats['cpu_max']:.1f}%, memory max {stats['mem_max']}; {stats['n']} samples; "
        f"all up after {t_up - t_start:.1f}s",
    )
    for n in EXTENSIONS:
        record_call(src=n, dst="600", direction="internal", result="service")
    assert ok == 20, f"only {ok}/20 calls had audio"


def _stats(t0: float, t1: float) -> dict:
    """docker stats samples of rpbx_asterisk that run.sh writes to /shared/stats.log."""
    path = lib.SHARED / "stats.log"
    cpu, mem = [], []
    for line in path.read_text().splitlines() if path.exists() else []:
        parts = line.split()
        if len(parts) < 4 or parts[1] != "rpbx_asterisk":
            continue
        ts = float(parts[0])
        if t0 <= ts <= t1:
            cpu.append(float(parts[2].rstrip("%")))
            mem.append(parts[3])
    if not cpu:
        return {"cpu_avg": 0.0, "cpu_max": 0.0, "mem_max": "?", "n": 0}
    return {
        "cpu_avg": sum(cpu) / len(cpu),
        "cpu_max": max(cpu),
        "mem_max": max(mem, key=_bytes),
        "n": len(cpu),
    }


def _bytes(text: str) -> float:
    m = re.match(r"([\d.]+)\s*([KMG]i?B|B)", text)
    if not m:
        return 0
    return (
        float(m.group(1))
        * {"B": 1, "KiB": 1024, "KB": 1000, "MiB": 1 << 20, "MB": 1e6, "GiB": 1 << 30, "GB": 1e9}[
            m.group(2)
        ]
    )


# ------------------------------------------------------------------------------- item 5
@pytest.mark.item(5)
def test_call_records(request, admin):
    """Call records list the calls the tests made, with the right direction and result"""
    if not CALLS:
        pytest.skip("no calls were made in this run")
    since = datetime.fromtimestamp(min(c["at"] for c in CALLS) - 120, UTC)
    time.sleep(3)  # the last record is written at hang-up
    items, page = [], 1
    while True:
        r = admin.get("/cdr", params={"from": since.isoformat(), "page": page, "page_size": 200})
        items += r["items"]
        if len(items) >= r["total"] or not r["items"]:
            break
        page += 1
    tests = [c for c in items if c["from_number"] in EXTENSIONS or c["to_number"] in EXTENSIONS
             or c["from_number"] == "09120001234" or c["to_number"].startswith("0215559")
             or c["extension"] in EXTENSIONS]  # fmt: skip
    missing = []
    pool = tests[::-1]  # oldest first, as in CALLS
    for want in CALLS:
        if want.get("result") is None:
            continue
        match = next(
            (
                c
                for c in pool
                if c["to_number"].endswith(want["dst"].lstrip("+"))
                and (want["src"] in (c["from_number"], c["extension"]))
                and c["direction"] == want["direction"]
            ),
            None,
        )
        if match is None:
            missing.append(f"{want['src']}->{want['dst']} ({want['direction']})")
            continue
        pool.remove(match)
        if match["result"] != want["result"]:
            missing.append(
                f"{want['src']}->{want['dst']}: result {match['result']}, expected {want['result']}"
            )
    note(request, f"{len(CALLS)} calls made, {len(tests)} test records found")
    assert not missing, "; ".join(missing[:15])


# ------------------------------------------------------------------------------- item 8
@pytest.mark.item(8)
@pytest.mark.after_restart
def test_after_restart(request, pw, admin):
    """After restarting all rpbx_* containers: panel, registration, call with audio, trunk"""
    if os.environ.get("E2E_PHASE") != "after_restart":
        pytest.skip("runs in the second phase (run.sh restarts the containers first)")
    status = admin.get("/status")
    trunk = lib.wait_for(
        lambda: next(
            (
                t
                for t in admin.get("/status/trunks")["items"]
                if t["name"] == lib.TRUNK and t["registration"] and "egist" in t["registration"]
            ),
            None,
        ),
        60,
        2,
        "test trunk registered again",
    )
    with Phone("1900", pw["1900"]) as a, Phone("1901", pw["1901"], tone=lib.TONE_PEER) as b:
        at_b = b.mark()
        at_a = a.call("1901")
        a.wait_confirmed(at_a)
        b.wait_confirmed(at_b)
        time.sleep(4)
        a.hangup()
        a.wait_disconnected(at_a)
    heard(a.rec, lib.TONE_PEER, 1.5)
    heard(b.rec, TONE_PHONE, 1.5)
    asterisk = (status.get("asterisk") or {}).get("state", "?")
    note(request, f"asterisk {asterisk}; trunk {trunk['registration']}; call with audio both ways")
    record_call(src="1900", dst="1901", direction="internal", result="answered")
    _ = timedelta

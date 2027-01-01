"""Small SIP phones for the smoke test: real INVITE and REFER requests with audio, as desk phones
send them (a Local channel skips the checks chan_pjsip makes before the dialplan runs).

Usage: sip_phone.py call <extension> <password> <number>
         calls the number, hangs up 1 s after an answer; prints for example
         "early=183 audio=3.1 final=404" (audio = seconds of sound heard before the end)
       sip_phone.py transfer <extension> <password> <extension 2> <password 2> <number>
         1 calls 2, 2 answers and transfers 1 to the number (blind, REFER); prints for example
         "transfer=404 caller=connected" (what 2 is told about the transfer; or caller=ended)
       sip_phone.py attended <the same>
         the same, but 2 calls the number first and hands 1 over while it hears the message there;
         prints for example "message=3.4 rang=yes caller=connected" (rang = 2 got the call back)
       sip_phone.py waiting <extension> <password> <extension 2> <password 2> <3> <password 3>
         1 calls 2, which has call waiting off; 3 calls 2 meanwhile; then 2 calls 3 itself and
         hands 1 over to 3; then 3 calls 2 again; prints for example
         "second=486 audio=5.2 own=200 caller=connected after=200"
       sip_phone.py refuse <the same as attended> <busy|ring>
         1 calls the number while phone 2 is busy (486) or only rings; prints what "call" prints
       sip_phone.py handed <the same as attended> <number 2>
         1 calls the number, phone 2 answers there and transfers 1 to number 2 (blind), where
         nobody is; prints for example "message=3.4 caller=ended"
       sip_phone.py reload <extension> <password> <extension 2> <password 2> <command>
         runs the command (new settings, loaded by the PBX) at three moments: just after phone 2
         registered, which is slow to answer OPTIONS; while 1 talks to 2, then 2 hangs up; while 1
         calls 2, which is busy; prints for example "answered=200 told=yes busy=486"
       sip_phone.py provider <user in the request URI> <number in To>
         a call from the address of the test provider, which puts the number called only in To;
         hangs up after 1 s; prints for example "answer=183"
"""

import hashlib
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time

SERVER = ("127.0.0.1", 5060)
TONE = bytes([0x10, 0x90] * 80)  # 20 ms of a loud 4 kHz tone (u-law)
SILENCE = {0xFF, 0x7F, 0xFE, 0x7E, 0xFD, 0x7D}


def token() -> str:
    return f"{random.getrandbits(48):x}"


def header(msg: str, name: str) -> str:
    m = re.search(rf"^{name} *: *(.*?)\r?$", msg, re.M | re.I)
    return m.group(1) if m else ""


class Phone:
    tone = TONE
    slow = 0.0  # seconds until it answers OPTIONS

    def __init__(self, user: str, password: str, address: str):
        self.user, self.password, self.address = user, password, address
        self.sip = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sip.bind((address, 0))
        self.rtp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rtp.bind((address, 0))
        self.inbox: queue.Queue[str] = queue.Queue()
        self.loud = 0  # packets with sound received
        self.ended = False  # the PBX sent BYE
        self.progress = ""  # last news about a transfer (NOTIFY with a SIP status line)
        self.media = None  # where the PBX wants our audio
        self.ringing: dict | None = None  # the dialog of an incoming call (answered at once)
        self.refuses = ""  # "busy" or "ring": what it does with a call instead of answering
        for loop in (self._read_sip, self._read_rtp, self._send_rtp):
            threading.Thread(target=loop, daemon=True).start()

    # ------------------------------------------------------------------ sockets
    def _read_sip(self):
        while True:
            msg = self.sip.recv(65535).decode(errors="replace")
            if msg.startswith(("OPTIONS", "NOTIFY", "UPDATE", "BYE")):
                self.ended |= msg.startswith("BYE")
                if news := re.search(r"\r\n\r\nSIP/2\.0 (\d+)", msg):
                    self.progress = news.group(1)
                if msg.startswith("OPTIONS"):
                    time.sleep(self.slow)
                self.reply(msg, "200 OK")
            elif msg.startswith("INVITE") and self.refuses:
                invite = msg
                self.reply(msg, "486 Busy Here" if self.refuses == "busy" else "180 Ringing", "r")
            elif msg.startswith("CANCEL"):
                self.reply(msg, "200 OK", "r")
                self.reply(invite, "487 Request Terminated", "r")
            elif msg.startswith("INVITE"):
                self.answer(msg)
            else:
                self.inbox.put(msg)

    def _read_rtp(self):
        while True:
            sound = self.rtp.recv(2048)[12:]
            if sum(b not in SILENCE for b in sound) > len(sound) / 2:
                self.loud += 1

    def _send_rtp(self):
        seq, ssrc = 0, random.getrandbits(32).to_bytes(4, "big")
        while True:
            if self.media:
                head = b"\x80\x00" + (seq % 65536).to_bytes(2, "big")
                self.rtp.sendto(head + (seq * 160).to_bytes(4, "big") + ssrc + self.tone, self.media)
                seq += 1
            time.sleep(0.02)

    # ----------------------------------------------------------------- messages
    @property
    def contact(self) -> str:
        return f"<sip:{self.user}@{self.address}:{self.sip.getsockname()[1]}>"

    def sdp(self) -> str:
        return (
            f"v=0\r\no=- 1 1 IN IP4 {self.address}\r\ns=-\r\nc=IN IP4 {self.address}\r\nt=0 0\r\n"
            f"m=audio {self.rtp.getsockname()[1]} RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\n"
        )

    def take_sdp(self, msg: str):
        host = re.search(r"^c=IN IP4 (\S+)", msg, re.M)
        port = re.search(r"^m=audio (\d+)", msg, re.M)
        if host and port:
            self.media = (host.group(1), int(port.group(1)))

    def reply(self, msg: str, status: str, tag: str = "", body: str = ""):
        lines = [f"SIP/2.0 {status}"]
        lines += [f"Via: {v}" for v in re.findall(r"^Via *: *(.*?)\r?$", msg, re.M | re.I)]
        to = header(msg, "To") + (f";tag={tag}" if tag else "")
        lines += [f"From: {header(msg, 'From')}", f"To: {to}"]
        lines += [f"{n}: {header(msg, n)}" for n in ("Call-ID", "CSeq")]
        lines += [f"Contact: {self.contact}"]
        if body:
            lines.append("Content-Type: application/sdp")
        lines += [f"Content-Length: {len(body)}", "", body]
        self.sip.sendto("\r\n".join(lines).encode(), SERVER)

    def send(self, method: str, uri: str, dialog: dict, cseq: int, extra=(), body="", branch=""):
        branch = branch or f"z9hG4bK{token()}"
        lines = [
            f"{method} {uri} SIP/2.0",
            f"Via: SIP/2.0/UDP {self.address}:{self.sip.getsockname()[1]};branch={branch};rport",
            "Max-Forwards: 70",
            f"From: {dialog['from']}",
            f"To: {dialog['to']}",
            f"Call-ID: {dialog['id']}",
            f"CSeq: {cseq} {method}",
            f"Contact: {self.contact}",
            *extra,
        ]
        if body:
            lines.append("Content-Type: application/sdp")
        lines += [f"Content-Length: {len(body)}", "", body]
        self.sip.sendto("\r\n".join(lines).encode(), SERVER)
        return branch

    def answer(self, invite: str):
        if self.ringing:  # sent again, or a change of the call: the same answer
            tag = self.ringing["tag"]
        else:
            tag = token()
            self.ringing = {
                "tag": tag,
                "from": f"{header(invite, 'To')};tag={tag}",
                "to": header(invite, "From"),
                "id": header(invite, "Call-ID"),
                "uri": re.search(r"<(.*?)>", header(invite, "Contact")).group(1),
                "cseq": 0,
            }
        self.take_sdp(invite)
        self.reply(invite, "200 OK", "" if "tag=" in header(invite, "To") else tag, self.sdp())

    def wait(self, pattern: str, timeout: float, call_id: str = "") -> str:
        """The next message that starts like this (of this call, if given); others are dropped."""
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            try:
                msg = self.inbox.get(timeout=left)
            except queue.Empty:
                break
            if re.match(pattern, msg) and call_id in header(msg, "Call-ID"):
                return msg
        sys.exit(f"{self.user}: nothing like {pattern} in {timeout} s")

    def request(self, method: str, uri: str, dialog: dict, extra=(), body="") -> str:
        """Sends a request, answers the password challenge; returns the first other response."""
        extra = list(extra)
        for auth in (True, False):
            dialog["cseq"] += 1
            branch = self.send(method, uri, dialog, dialog["cseq"], extra, body)
            answer = self.wait(r"SIP/2\.0 (?!100)", 10, dialog["id"])
            if not auth or not re.match(r"SIP/2\.0 40[17]", answer):
                break
            if method == "INVITE":
                to = dialog | {"to": header(answer, "To")}
                self.send("ACK", uri, to, dialog["cseq"], branch=branch)
            extra.append(self.authorization(method, uri, answer))
        dialog["branch"] = branch
        return answer

    def authorization(self, method: str, uri: str, answer: str) -> str:
        proxy = "Proxy-Authenticate" if header(answer, "Proxy-Authenticate") else "WWW-Authenticate"
        c = dict(re.findall(r'(\w+)="?([^",]+)"?', header(answer, proxy)))

        def md5(text: str) -> str:
            return hashlib.md5(text.encode()).hexdigest()

        ha1, ha2 = md5(f"{self.user}:{c['realm']}:{self.password}"), md5(f"{method}:{uri}")
        cnonce = token()
        response = md5(f"{ha1}:{c['nonce']}:00000001:{cnonce}:auth:{ha2}")
        return (
            f'{proxy.replace("Authenticate", "Authorization").replace("WWW-", "")}: Digest '
            f'username="{self.user}", realm="{c["realm"]}", nonce="{c["nonce"]}", uri="{uri}", '
            f'response="{response}", algorithm=MD5, qop=auth, nc=00000001, cnonce="{cnonce}"'
            + (f', opaque="{c["opaque"]}"' if "opaque" in c else "")
        )

    # -------------------------------------------------------------------- calls
    def new_dialog(self, number: str) -> dict:
        me = f"<sip:{self.user}@127.0.0.1>;tag={token()}"
        return {"from": me, "to": f"<sip:{number}@127.0.0.1>", "id": token(), "cseq": 0}

    def register(self, seconds: int = 120):
        answer = self.request(
            "REGISTER", "sip:127.0.0.1", self.new_dialog(self.user), [f"Expires: {seconds}"]
        )
        if not answer.startswith("SIP/2.0 200"):
            sys.exit(f"{self.user}: not registered: {answer.splitlines()[0]}")

    def invite(self, number: str) -> tuple[dict, str]:
        """Dials; returns the dialog and the first response after 100 Trying."""
        uri, dialog = f"sip:{number}@127.0.0.1", self.new_dialog(number)
        dialog["uri"] = uri
        answer = self.request("INVITE", uri, dialog, body=self.sdp())
        self.take_sdp(answer)
        return dialog, answer

    def ack(self, dialog: dict, answer: str):
        """ACK of the final answer; after 200 OK the dialog gets the address of the PBX."""
        dialog["to"] = header(answer, "To")
        if answer.startswith("SIP/2.0 2"):
            dialog["uri"] = re.search(r"<(.*?)>", header(answer, "Contact")).group(1)
            self.send("ACK", dialog["uri"], dialog, dialog["cseq"])
        else:
            self.send("ACK", dialog["uri"], dialog, dialog["cseq"], branch=dialog["branch"])


def dial(phone: Phone, number: str) -> tuple[dict, str, str]:
    """Calls the number: the dialog, the last response before the final one, and the final one."""
    dialog, answer = phone.invite(number)
    early = "none"
    while answer.startswith("SIP/2.0 1"):
        early = answer.split()[1]
        phone.take_sdp(answer)
        answer = phone.wait(r"SIP/2\.0 (?!100)", 40)
    phone.take_sdp(answer)
    phone.ack(dialog, answer)
    return dialog, early, answer


def call(user: str, password: str, number: str):
    phone = Phone(user, password, "127.0.0.2")
    phone.register()
    dialog, early, answer = dial(phone, number)
    if answer.startswith("SIP/2.0 2"):
        time.sleep(1)
        phone.request("BYE", dialog["uri"], dialog)
    phone.register(0)
    print(f"early={early} audio={phone.loud * 0.02:.1f} final={answer.split()[1]}")


def two_phones(user: str, password: str, user2: str, password2: str, number: str = ""):
    """1 calls 2 (or a number where 2 rings) and 2 answers: both phones and the dialog of 1."""
    a, b = Phone(user, password, "127.0.0.2"), Phone(user2, password2, "127.0.0.3")
    a.register()
    b.register()
    dialog, answer = a.invite(number or user2)
    while answer.startswith("SIP/2.0 1"):
        answer = a.wait(r"SIP/2\.0 (?!100)", 10)
    a.take_sdp(answer)
    a.ack(dialog, answer)
    time.sleep(1)
    return a, b, dialog


def transfer(user: str, password: str, user2: str, password2: str, number: str):
    a, b, dialog = two_phones(user, password, user2, password2)
    dialog_b = b.ringing
    refer = b.request(
        "REFER", dialog_b["uri"], dialog_b, [f"Refer-To: <sip:{number}@127.0.0.1>"]
    )
    time.sleep(1)
    before = a.loud
    time.sleep(2)
    # Still connected: no BYE, and the caller hears the other phone's tone (100 packets in 2 s).
    connected = not a.ended and not b.ended and a.loud - before > 60
    told = b.progress or refer.split()[1]
    print(f"transfer={told} caller={'connected' if connected else 'ended'}")
    if not a.ended:
        a.request("BYE", dialog["uri"], dialog)
    a.register(0)
    b.register(0)


def attended(user: str, password: str, user2: str, password2: str, number: str):
    a, b, dialog = two_phones(user, password, user2, password2)
    first, b.ringing = b.ringing, None
    second, answer = b.invite(number)
    if not answer.startswith("SIP/2.0 183"):
        sys.exit(f"no message for the second call: {answer.splitlines()[0]}")
    tags = [re.search(r"tag=([^;]+)", t).group(1) for t in (header(answer, "To"), second["from"])]
    time.sleep(1)
    before = a.loud
    replaces = f"{second['id']}%3Bto-tag%3D{tags[0]}%3Bfrom-tag%3D{tags[1]}"
    refer_to = f"Refer-To: <sip:{number}@127.0.0.1?Replaces={replaces}>"
    b.request("REFER", first["uri"], first, [refer_to])
    end = time.monotonic() + 10
    while not b.ringing and time.monotonic() < end:
        time.sleep(0.02)
    message = (a.loud - before) * 0.02
    time.sleep(1)
    before = a.loud
    time.sleep(2)
    connected = not a.ended and a.loud - before > 60
    print(
        f"message={message:.1f} rang={'yes' if b.ringing else 'no'} "
        f"caller={'connected' if connected else 'ended'}"
    )
    if not a.ended:
        a.request("BYE", dialog["uri"], dialog)
    a.register(0)
    b.register(0)


def waiting(user: str, password: str, user2: str, password2: str, user3: str, password3: str):
    a, b, dialog = two_phones(user, password, user2, password2)
    c = Phone(user3, password3, "127.0.0.4")
    c.register()
    _, _, refused = dial(c, user2)
    audio = c.loud * 0.02
    first, b.ringing = b.ringing, None
    second, _, own = dial(b, user3)
    time.sleep(1)
    tags = [re.search(r"tag=([^;]+)", t).group(1) for t in (second["to"], second["from"])]
    replaces = f"{second['id']}%3Bto-tag%3D{tags[0]}%3Bfrom-tag%3D{tags[1]}"
    refer_to = f"Refer-To: <sip:{user3}@127.0.0.1?Replaces={replaces}>"
    b.request("REFER", first["uri"], first, [refer_to])
    time.sleep(2)
    before = a.loud
    time.sleep(2)
    connected = not a.ended and a.loud - before > 60
    # Free again: the calls 2 handed over are not its own any more.
    third, _, after = dial(c, user2)
    print(
        f"second={refused.split()[1]} audio={audio:.1f} own={own.split()[1]} "
        f"caller={'connected' if connected else 'ended'} after={after.split()[1]}"
    )
    if after.startswith("SIP/2.0 2"):
        c.request("BYE", third["uri"], third)
    if not a.ended:
        a.request("BYE", dialog["uri"], dialog)
    for phone in (a, b, c):
        phone.register(0)


def refuse(user: str, password: str, user2: str, password2: str, number: str, how: str):
    phone = Phone(user2, password2, "127.0.0.3")
    phone.refuses = how
    phone.register()
    call(user, password, number)
    phone.register(0)


def handed(user: str, password: str, user2: str, password2: str, number: str, number2: str):
    a, b, dialog = two_phones(user, password, user2, password2, number)
    b.request("REFER", b.ringing["uri"], b.ringing, [f"Refer-To: <sip:{number2}@127.0.0.1>"])
    b.media = None
    before, end = a.loud, time.monotonic() + 15
    while not a.ended and time.monotonic() < end:
        time.sleep(0.05)
    message = (a.loud - before) * 0.02
    print(f"message={message:.1f} caller={'ended' if a.ended else 'connected'}")
    if not a.ended:
        a.request("BYE", dialog["uri"], dialog)
    a.register(0)
    b.register(0)


def reload(user: str, password: str, user2: str, password2: str, command: str):
    def load():
        subprocess.run(command, shell=True, check=True)
        time.sleep(1)

    a, b = Phone(user, password, "127.0.0.2"), Phone(user2, password2, "127.0.0.3")
    a.register()
    b.slow = 0.35  # as a Cisco 7940
    b.register()
    time.sleep(0.2)
    load()
    dialog, _, answered = dial(a, user2)
    load()
    if b.ringing:
        b.request("BYE", b.ringing["uri"], b.ringing)
    time.sleep(1)
    told = a.ended
    b.refuses = "busy"
    dialog, answer = a.invite(user2)
    load()
    while answer.startswith("SIP/2.0 1"):
        answer = a.wait(r"SIP/2\.0 (?!100)", 20, dialog["id"])
    a.ack(dialog, answer)
    print(f"answered={answered.split()[1]} told={'yes' if told else 'no'} busy={answer.split()[1]}")
    a.register(0)
    b.register(0)


def provider(user: str, number: str):
    trunk = Phone("09123334444", "", "127.0.0.1")
    dialog = trunk.new_dialog(number)
    dialog["uri"] = f"sip:{user}@127.0.0.1"
    answer = trunk.request("INVITE", dialog["uri"], dialog, body=trunk.sdp())
    time.sleep(1)
    trunk.send("CANCEL", dialog["uri"], dialog, dialog["cseq"], branch=dialog["branch"])
    time.sleep(0.5)
    print(f"answer={answer.split()[1]}")


if __name__ == "__main__":
    commands = (call, transfer, attended, waiting, refuse, handed, reload, provider)
    {c.__name__: c for c in commands}[sys.argv[1]](*sys.argv[2:])

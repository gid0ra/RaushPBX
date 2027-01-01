"""Helpers for the RaushPBX end-to-end tests: panel API, AMI, simulated phones (pjsua),
tone analysis, TFTP and raw SIP. Runs inside the rpbx_e2e container (host network)."""

from __future__ import annotations

import contextlib
import hashlib
import math
import os
import random
import re
import socket
import struct
import subprocess
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import requests

PBX = os.environ["E2E_PBX_ADDRESS"]  # the PBX's LAN address; phones talk to it from there too
API = os.environ.get("E2E_API", "http://127.0.0.1:8480/api")
SHARED = Path(os.environ.get("E2E_SHARED", "/shared"))
OUT = Path(os.environ.get("E2E_OUT", "/out"))
WORK = SHARED / "work"

# Test data only: these numbers and names; everything else on the PBX is left alone.
EXT_FIRST, EXT_LAST = 1900, 1919
MENU, GROUP_RINGALL, GROUP_HUNT, QUEUE = "2099", "2198", "2199", "2299"
TRUNK, ROUTE = "e2esim", "e2eroute"
PREFIX = "8"  # outbound route prefix for the test route (8 + number -> trunk simulator)
DID_EXT, DID_MENU, DID_OPEN, DID_CLOSED = "02155590001", "02155590002", "02155590003", "02155590004"
SCHEDULE_PREFIX = "E2E "
SIM_PASSWORD = "SimTrunk-Pass-123"  # tests/trunksim: a public test value, loopback only

TONE_PHONE = 600  # Hz played by a phone (caller side unless a test says otherwise)
TONE_PEER = 1000  # Hz played by the answering phone
TONE_SIM = 1400  # Hz played by the trunk simulator


def wait_for(check, timeout: float = 10, interval: float = 0.3, what: str = "condition"):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = check()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout}s waiting for {what} (last: {last!r})")


# ----------------------------------------------------------------------------------- API
class Api:
    """The panel API, logged in as a panel user (cookie session + CSRF header)."""

    def __init__(self, username: str, password: str):
        self.s = requests.Session()
        r = self.s.post(f"{API}/auth/login", json={"username": username, "password": password})
        r.raise_for_status()

    def call(self, method: str, path: str, json=None, ok=(200, 201, 204), **kw):
        headers = {"X-CSRF-Token": self.s.cookies.get("rpbx_csrf", "")}
        r = self.s.request(method, f"{API}{path}", json=json, headers=headers, timeout=30, **kw)
        if ok and r.status_code not in ok:
            raise AssertionError(f"{method} {path}: {r.status_code} {r.text[:300]}")
        return r

    def get(self, path, **kw):
        return self.call("GET", path, **kw).json()

    def post(self, path, json=None, **kw):
        r = self.call("POST", path, json=json, **kw)
        return r.json() if r.content else None

    def put(self, path, json=None, **kw):
        r = self.call("PUT", path, json=json, **kw)
        return r.json() if r.content else None

    def patch(self, path, json=None, **kw):
        r = self.call("PATCH", path, json=json, **kw)
        return r.json() if r.content else None

    def delete(self, path, **kw):
        return self.call("DELETE", path, ok=(200, 204, 404), **kw)

    def apply(self):
        """Write the Asterisk config and reload now (instead of waiting for the debounce)."""

        def done():  # the API may be writing it itself, after an earlier change
            r = self.call("POST", "/asterisk/apply", ok=(200, 201, 204, 409))
            return r.status_code != 409

        wait_for(done, 30, 1, "apply of the configuration")


# ----------------------------------------------------------------------------------- AMI
class Ami:
    """A small AMI client (actions with one response, or a list of events)."""

    def __init__(self, port: int, username: str, secret: str, host: str = "127.0.0.1"):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.f = self.sock.makefile("rb")
        self.f.readline()
        self.lock = threading.Lock()
        r = self.action("Login", Username=username, Secret=secret, Events="off")
        if r.get("Response") != "Success":
            raise AssertionError(f"AMI login on {port} failed: {r}")

    def _read(self) -> dict:
        msg: dict = {}
        while line := self.f.readline().decode(errors="replace").rstrip("\r\n"):
            if ": " in line:
                k, v = line.split(": ", 1)
                msg[k] = v
        return msg

    def action(self, name: str, **kv) -> dict:
        with self.lock:
            aid = f"e2e{random.getrandbits(32):x}"
            data = f"Action: {name}\r\nActionID: {aid}\r\n"
            for k, v in kv.items():
                for item in v if isinstance(v, list) else [v]:
                    data += f"{k}: {item}\r\n"
            self.sock.sendall((data + "\r\n").encode())
            while True:
                msg = self._read()
                if msg.get("ActionID") == aid and "Response" in msg:
                    return msg

    def events(self, name: str, complete: str, **kv) -> list[dict]:
        """An action that answers with a list of events, ended by ``complete``."""
        with self.lock:
            aid = f"e2e{random.getrandbits(32):x}"
            data = f"Action: {name}\r\nActionID: {aid}\r\n" + "".join(
                f"{k}: {v}\r\n" for k, v in kv.items()
            )
            self.sock.sendall((data + "\r\n").encode())
            out = []
            while True:
                msg = self._read()
                if msg.get("ActionID") != aid:
                    continue
                if msg.get("Response") == "Error":
                    return []
                if msg.get("Event") == complete:
                    return out
                if "Event" in msg:
                    out.append(msg)

    def command(self, cmd: str) -> str:
        """A CLI command through AMI (read-only checks)."""
        with self.lock:
            aid = f"e2e{random.getrandbits(32):x}"
            self.sock.sendall(
                f"Action: Command\r\nActionID: {aid}\r\nCommand: {cmd}\r\n\r\n".encode()
            )
            lines = []
            while True:
                line = self.f.readline().decode(errors="replace").rstrip("\r\n")
                if line == "" and lines and any(x.startswith("ActionID") for x in lines):
                    break
                lines.append(line)
            return "\n".join(x[len("Output: ") :] if x.startswith("Output: ") else x for x in lines)

    def close(self):
        with contextlib.suppress(OSError):
            self.sock.close()


# ----------------------------------------------------------------------------------- tones
def write_tone(path: Path, hz: int, seconds: float = 30, rate: int = 16000):
    """A sine tone as 16-bit mono WAV (what a simulated phone 'says')."""
    n = int(seconds * rate)
    frames = b"".join(
        struct.pack("<h", int(9000 * math.sin(2 * math.pi * hz * i / rate))) for i in range(n)
    )
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def read_wav(path: Path) -> tuple[list[float], int]:
    with wave.open(str(path), "rb") as w:
        rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise AssertionError(f"{path.name}: {width * 8}-bit audio, expected 16-bit")
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)[::channels]
    return [s / 32768 for s in samples], rate


def tone_share(samples: list[float], rate: int, hz: float) -> float:
    """Share of the signal's power at ``hz`` (Goertzel), 0..1. Silence counts as 0."""
    if not samples:
        return 0.0
    k = 2 * math.cos(2 * math.pi * hz / rate)
    s1 = s2 = 0.0
    for x in samples:
        s1, s2 = x + k * s1 - s2, s1
    power = (s1 * s1 + s2 * s2 - k * s1 * s2) / len(samples)
    total = sum(x * x for x in samples)
    return 0.0 if total < 1e-6 else min(1.0, 2 * power / total)


def tone_seconds(path: Path, hz: float, window: float = 0.5, threshold: float = 0.5) -> list[bool]:
    """For each ``window`` seconds of a recording: is the tone ``hz`` the main sound?"""
    samples, rate = read_wav(path)
    step = int(window * rate)
    return [
        tone_share(samples[i : i + step], rate, hz) >= threshold
        for i in range(0, len(samples) - step + 1, step)
    ]


def heard(path: Path, hz: float, min_seconds: float = 1.0, window: float = 0.5) -> float:
    """Seconds of the tone ``hz`` in a recording; asserts at least ``min_seconds``."""
    if not path.exists():
        raise AssertionError(f"no recording {path.name}")
    secs = sum(tone_seconds(path, hz, window)) * window
    if secs < min_seconds:
        raise AssertionError(f"{path.name}: {hz} Hz heard {secs:.1f}s, expected >= {min_seconds}s")
    return secs


# ----------------------------------------------------------------------------------- pjsua
_port_lock = threading.Lock()
_next_port = [21000]


def _ports(n: int = 40) -> int:
    with _port_lock:
        p = _next_port[0]
        _next_port[0] += n
        if _next_port[0] > 29000:
            _next_port[0] = 21000
        return p


# Codecs pjsua knows; a phone offers exactly one of the first three.
CODECS = ("PCMU", "PCMA", "G722", "speex", "iLBC", "GSM")


@dataclass
class Phone:
    """A simulated phone: pjsua with null audio, playing a tone and recording all calls.

    Driven through pjsua's console on stdin; its log (stdout) tells the call and
    registration states."""

    number: str
    password: str
    tone: int = TONE_PHONE
    register: bool = True
    auto_answer: int | None = 200  # SIP code to answer incoming calls with; None = let ring
    name: str = ""
    codec: str = "PCMU"  # the only codec the phone offers: PCMU, PCMA or G722
    proc: subprocess.Popen | None = None
    log: list[str] = field(default_factory=list)
    rec: Path | None = None
    started: float = 0.0

    def start(self, wait_registered: bool = True) -> Phone:
        WORK.mkdir(parents=True, exist_ok=True)
        tag = self.name or self.number
        tone_file = WORK / f"tone-{self.tone}.wav"
        if not tone_file.exists():
            write_tone(tone_file, self.tone)
        self.rec = WORK / f"rec-{tag}-{random.getrandbits(24):06x}.wav"
        sip_port = _ports()
        args = [
            "stdbuf",  # line-buffered log on the pipe, so states are seen at once
            "-oL",
            "-eL",
            "pjsua",
            "--null-audio",
            "--no-tcp",
            f"--ip-addr={PBX}",
            f"--bound-addr={PBX}",
            f"--local-port={sip_port}",
            f"--rtp-port={sip_port + 2}",
            f"--add-codec={self.codec}",
            *(f"--dis-codec={c}" for c in CODECS if c != self.codec),
            "--no-vad",
            "--ec-tail=0",
            f"--play-file={tone_file}",
            "--auto-play",
            f"--rec-file={self.rec}",
            "--auto-rec",
            "--max-calls=4",
            "--log-level=4",
            "--app-log-level=4",
            "--norefersub",
            f"--id=sip:{self.number}@{PBX}",
            f"--username={self.number}",
            f"--password={self.password}",
            "--realm=*",
        ]
        if self.register:
            args += [f"--registrar=sip:{PBX}", "--reg-timeout=300"]
        if self.auto_answer is not None:
            args.append(f"--auto-answer={self.auto_answer}")
        self.proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        self.started = time.monotonic()
        threading.Thread(target=self._reader, daemon=True).start()
        if self.register and wait_registered:
            self.wait_log(r"registration success|Registration complete|status=200 \(OK\)", 15)
        return self

    def _reader(self):
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            self.log.append(line.rstrip("\n"))

    def send(self, *lines: str, pause: float = 0.4):
        assert self.proc and self.proc.stdin
        for line in lines:
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
            time.sleep(pause)

    def text(self) -> str:
        return "\n".join(self.log)

    def wait_log(self, pattern: str, timeout: float = 10, since: int = 0) -> str:
        rx = re.compile(pattern)

        def found():
            for line in self.log[since:]:
                if rx.search(line):
                    return line
            return None

        return wait_for(found, timeout, what=f"{self.number}: /{pattern}/")

    def mark(self) -> int:
        return len(self.log)

    def call(self, target: str) -> int:
        """Dial ``target`` (a number at the PBX). Returns the log position before the call."""
        at = self.mark()
        self.send("m", f"sip:{target}@{PBX}")
        return at

    def answer(self):
        """Answer a ringing call (for a phone with ``auto_answer=None``)."""
        self.send("a", "200")

    def wait_confirmed(self, since: int = 0, timeout: float = 15):
        return self.wait_log(r"state changed to CONFIRMED|CONFIRMED", timeout, since)

    def wait_disconnected(self, since: int = 0, timeout: float = 20):
        return self.wait_log(r"DISCONN", timeout, since)

    def dtmf(self, digits: str):
        self.send("#", digits)

    def hangup(self):
        self.send("h")

    def hold(self):
        self.send("H")

    def unhold(self):
        self.send("v")

    def transfer(self, target: str):
        self.send("x", f"sip:{target}@{PBX}")

    def stop(self):
        if not self.proc:
            return
        logs = OUT / "phones"
        logs.mkdir(parents=True, exist_ok=True)
        if self.rec:
            (logs / f"{self.rec.stem}.log").write_text(self.text())
        with contextlib.suppress(Exception):
            self.send("h", pause=0.2)
            self.send("q", pause=0.2)
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        self.proc = None

    def __enter__(self):
        return self.start() if not self.proc else self

    def __exit__(self, *exc):
        self.stop()


# ----------------------------------------------------------------------------------- SIP
def _reply(text: str, code: str) -> bytes:
    """A response to a SIP request (headers copied as RFC 3261 asks)."""
    out = f"SIP/2.0 {code}\r\n"
    for name in ("Via", "From", "To", "Call-ID", "CSeq"):
        for m in re.finditer(rf"^{name}:.*$", text, re.M | re.I):
            out += m.group(0).rstrip("\r") + "\r\n"
    return (out + "Content-Length: 0\r\n\r\n").encode()


class CiscoSim:
    """A Cisco 79xx as far as SIP goes: listens on ``port`` (the port in its Via and Contact),
    sends from a random port, answers OPTIONS (qualify) and NOTIFY with 200 and INVITE with 486
    (with ``rings`` only 180, until the caller gives up). Another ``agent`` makes it another phone."""

    def __init__(
        self, user: str, password: str, port: int = 5070, agent: str = "Cisco-CP7962G/9.4.2-e2e"
    ):
        self.user, self.password, self.port, self.agent = user, password, port, agent
        self.rings = False
        self.notifies: list[str] = []  # events of the NOTIFY requests
        self.named = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.named.bind((PBX, port))
        self.named.settimeout(0.2)
        self.sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sender.bind((PBX, 0))
        self.sender.settimeout(0.2)
        self.responses: list[tuple[str, str]] = []  # (where, message)
        self.invites: list[str] = []
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while self.running:
            for where, sock in (("named", self.named), ("source", self.sender)):
                try:
                    data, addr = sock.recvfrom(65535)
                except (TimeoutError, OSError):
                    continue
                text = data.decode(errors="replace")
                first = text.split("\r\n", 1)[0]
                if first.startswith("SIP/2.0 "):
                    self.responses.append((where, text))
                elif first.startswith("OPTIONS"):
                    sock.sendto(_reply(text, "200 OK"), addr)
                elif first.startswith("NOTIFY"):
                    event = re.search(r"^Event: *(\S+)", text, re.M | re.I)
                    self.notifies.append(event.group(1) if event else "")
                    sock.sendto(_reply(text, "200 OK"), addr)
                elif first.startswith("INVITE"):
                    self.invites.append(f"{where}: {first}")
                    code = "180 Ringing" if self.rings else "486 Busy Here"
                    sock.sendto(_reply(text, code), addr)
                    invite = text
                elif first.startswith("CANCEL"):
                    sock.sendto(_reply(text, "200 OK"), addr)
                    sock.sendto(_reply(invite, "487 Request Terminated"), addr)
                elif first.startswith("BYE"):
                    sock.sendto(_reply(text, "200 OK"), addr)

    def register(self, expires: int = 120) -> str:
        """REGISTER without rport. Returns where the final answer arrived: named or source."""
        call_id, tag = f"{random.getrandbits(48):x}@e2e", f"{random.getrandbits(32):x}"

        def send(cseq, auth=""):
            self.responses.clear()
            self.sender.sendto(
                (
                    f"REGISTER sip:{PBX} SIP/2.0\r\n"
                    f"Via: SIP/2.0/UDP {PBX}:{self.port};branch=z9hG4bK{random.getrandbits(40):x}\r\n"
                    f"Max-Forwards: 70\r\nFrom: <sip:{self.user}@{PBX}>;tag={tag}\r\n"
                    f"To: <sip:{self.user}@{PBX}>\r\nCall-ID: {call_id}\r\nCSeq: {cseq} REGISTER\r\n"
                    f"Contact: <sip:{self.user}@{PBX}:{self.port}>\r\nExpires: {expires}\r\n"
                    f"User-Agent: {self.agent}\r\n{auth}Content-Length: 0\r\n\r\n"
                ).encode(),
                (PBX, 5060),
            )

            def final():
                for where, text in self.responses:
                    if not text.startswith("SIP/2.0 100") and re.search(
                        rf"^CSeq: *{cseq} REGISTER", text, re.M | re.I
                    ):
                        return where, text
                return None

            return wait_for(final, 6, 0.05, "answer to REGISTER")

        where, answer = send(1)
        m = re.search(r"WWW-Authenticate: Digest (.*)", answer)
        if not m:
            raise AssertionError("no challenge: " + answer.split("\r\n", 1)[0])
        ch = dict(re.findall(r'(\w+)="?([^",\r\n]+)"?', m.group(1)))
        uri = f"sip:{PBX}"
        ha1 = hashlib.md5(f"{self.user}:{ch['realm']}:{self.password}".encode()).hexdigest()
        ha2 = hashlib.md5(f"REGISTER:{uri}".encode()).hexdigest()
        cnonce = f"{random.getrandbits(32):x}"
        resp = hashlib.md5(f"{ha1}:{ch['nonce']}:00000001:{cnonce}:auth:{ha2}".encode()).hexdigest()
        auth = (
            f'Authorization: Digest username="{self.user}", realm="{ch["realm"]}", '
            f'nonce="{ch["nonce"]}", uri="{uri}", response="{resp}", algorithm=MD5, '
            f'qop=auth, nc=00000001, cnonce="{cnonce}"\r\n'
        )
        where2, answer = send(2, auth)
        if not answer.startswith("SIP/2.0 200"):
            raise AssertionError("not registered: " + answer.split("\r\n", 1)[0])
        if where != where2:
            raise AssertionError(f"challenge to {where}, 200 OK to {where2}")
        return where2

    def close(self, unregister: bool = True):
        if unregister:  # remove the contact again
            with contextlib.suppress(Exception):
                self.register(expires=0)
        self.running = False
        time.sleep(0.3)
        self.named.close()
        self.sender.close()


# ----------------------------------------------------------------------------------- TFTP
def tftp_get(name: str, server: str = PBX, timeout: float = 3) -> tuple[bytes | None, str]:
    """Read a file over TFTP (octet). Returns (content, "") or (None, error message)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((PBX, 0))
    sock.settimeout(timeout)
    try:
        sock.sendto(b"\x00\x01" + name.encode() + b"\x00octet\x00", (server, 69))
        data, expect, peer = b"", 1, None
        while True:
            try:
                pkt, addr = sock.recvfrom(65536)
            except TimeoutError:
                return None, "timeout"
            if peer is None:
                peer = addr
            op = struct.unpack("!H", pkt[:2])[0]
            if op == 5:
                return None, pkt[4:].rstrip(b"\x00").decode(errors="replace")
            block = struct.unpack("!H", pkt[2:4])[0]
            sock.sendto(b"\x00\x04" + pkt[2:4], peer)
            if op == 3 and block == expect:
                data += pkt[4:]
                expect = (expect + 1) % 65536
                if len(pkt) - 4 < 512:
                    return data, ""
    finally:
        sock.close()


# ----------------------------------------------------------------------------------- sim
def sim_log() -> list[str]:
    path = SHARED / "sim.log"
    return path.read_text().splitlines() if path.exists() else []

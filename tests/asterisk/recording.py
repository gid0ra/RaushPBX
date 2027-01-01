"""Recording of calls with real phones (SIP and audio), for the smoke test: who is recorded, when,
and that nobody else is heard. Each phone says a tone of its own, so a file shows whose voice is
in it. Needs the configuration "recording" of render_config.py (1097 never, 1099 on request, 2201
never), or "recording-off" with the argument "off".

Usage: recording.py <folder of the recordings, as rpbx_api sees it> [off]
"""

import math
import os
import re
import sys
import time
from array import array
from pathlib import Path

from sip_phone import Phone, dial, header

TONES = {"1095": 500, "1096": 800, "1097": 1200, "1098": 1700, "1099": 2300}
RATE = 16000
STEP = RATE // 10


def ulaw(x: int) -> int:
    sign, x = (0x80 if x < 0 else 0), min(abs(x), 32635) + 132
    exponent = max(0, x.bit_length() - 8)
    return ~(sign | exponent << 4 | (x >> (exponent + 3)) & 15) & 255


class Caller(Phone):
    """A phone with its own tone, without clock drift, that can send key presses."""

    def __init__(self, number: str):
        step = 2 * math.pi * TONES[number] / 8000
        self.tone = bytes(ulaw(round(9000 * math.sin(step * i))) for i in range(160))
        super().__init__(number, f"Smoke{number}Password-123", f"127.0.0.{int(number) - 1080}")
        self.register()

    def _send_rtp(self):
        seq, ssrc, at = 0, os.urandom(4), time.monotonic()
        while True:
            if self.media:
                head = b"\x80\x00" + (seq % 65536).to_bytes(2, "big")
                stamp = (seq * 160 % 2**32).to_bytes(4, "big")
                self.rtp.sendto(head + stamp + ssrc + self.tone, self.media)
            seq, at = seq + 1, at + 0.02
            time.sleep(max(0.0, at - time.monotonic()))

    def sdp(self) -> str:
        return super().sdp().replace("RTP/AVP 0", "RTP/AVP 0 101") + (
            "a=rtpmap:101 telephone-event/8000\r\na=fmtp:101 0-16\r\n"
        )

    def reply(self, msg: str, status: str, tag: str = "", body: str = ""):
        if msg.startswith("INVITE") and status.startswith("180"):
            self.rings = msg
        super().reply(msg, status, tag, body)

    def pick_up(self):
        """Takes the call it only let ring (refuses = "ring")."""
        self.refuses = ""
        self.answer(self.rings)

    def call(self, number: str) -> dict:
        dialog, _, answer = dial(self, number)
        if not answer.startswith("SIP/2.0 2"):
            sys.exit(f"{self.user} -> {number}: {answer.splitlines()[0]}")
        return dialog

    def taken(self) -> dict:
        """The call this phone has picked up; it is free for the next one."""
        end = time.monotonic() + 5
        while not self.ringing and time.monotonic() < end:
            time.sleep(0.02)
        dialog, self.ringing = self.ringing, None
        return dialog

    def bye(self, dialog: dict):
        self.request("BYE", dialog["uri"], dialog)

    def blind(self, dialog: dict, number: str):
        self.request("REFER", dialog["uri"], dialog, [f"Refer-To: <sip:{number}@127.0.0.1>"])

    def attended(self, first: dict, second: dict, number: str):
        tags = [re.search(r"tag=([^;>]+)", second[k]).group(1) for k in ("to", "from")]
        replaces = f"{second['id']}%3Bto-tag%3D{tags[0]}%3Bfrom-tag%3D{tags[1]}"
        refer_to = f"Refer-To: <sip:{number}@127.0.0.1?Replaces={replaces}>"
        self.request("REFER", first["uri"], first, [refer_to])

    def press(self, keys: str):
        media, self.media = self.media, None
        ssrc, seq = os.urandom(4), 1000
        for key in keys:
            stamp = (int(time.time() * 8000) % 2**32).to_bytes(4, "big")
            for n in range(1, 9):
                head = bytes([0x80, 101 | (0x80 if n == 1 else 0)]) + seq.to_bytes(2, "big")
                event = bytes([10 if key == "*" else int(key), 10 | (0x80 if n > 5 else 0)])
                length = (160 * min(n, 6)).to_bytes(2, "big")
                self.rtp.sendto(head + stamp + ssrc + event + length, media)
                seq += 1
                time.sleep(0.02)
            time.sleep(0.1)
        self.media = media


def level(part: array, tone: int) -> float:
    """How loud one tone is. A tenth of a second holds whole periods of every tone here."""
    k = 4 * math.pi * tone / RATE  # every second sample
    some = part[::2]
    cos = sum(x * math.cos(k * i) for i, x in enumerate(some))
    sin = sum(x * math.sin(k * i) for i, x in enumerate(some))
    return math.hypot(cos, sin) / len(some)


def heard(path: Path) -> tuple[float, set[str]]:
    """Seconds of the file, and the phones whose tone is in it."""
    audio = array("h")
    audio.frombytes(path.read_bytes()[: path.stat().st_size // 2 * 2])
    found: dict[str, int] = {}
    for at in range(0, len(audio) - STEP + 1, STEP):
        for phone, tone in TONES.items():
            if level(audio[at : at + STEP], tone) > 1000:
                found[phone] = found.get(phone, 0) + 1
    # One step at the edge of a tone is not clean.
    return len(audio) / RATE, {phone for phone, n in found.items() if n > 1}


failed = False


def expect(folder: Path, title: str, files: list[tuple[str, float]], never: tuple[str, ...] = ()):
    """``files``: (phone, seconds) of every part; ``never``: who was the reason that a part is
    missing, each time it was decided."""
    global failed
    time.sleep(1.2)
    problems = []
    if left := list((folder / "live").iterdir()):
        problems.append(f"still being written: {[p.name for p in left]}")
    parts, reasons = [], []
    for path in sorted((folder / "done").iterdir()):
        owner = path.stem.split("_", 4)[4]
        if path.suffix == ".never":
            reasons.append(owner)
        else:
            seconds, voices = heard(path)
            parts.append((owner, seconds))
            if voices != {owner}:
                problems.append(f"heard in the file of {owner}: {sorted(voices)}")
        path.unlink()
    want, parts = sorted(files), sorted(parts)
    if [o for o, _ in want] != [o for o, _ in parts] or any(
        abs(a - b) > 0.5 for (_, a), (_, b) in zip(want, parts, strict=False)
    ):
        problems.append(f"expected {want}, got {[(o, round(s, 1)) for o, s in parts]}")
    if tuple(reasons) != never:
        problems.append(f"reasons {reasons}, expected {list(never)}")
    failed |= bool(problems)
    print("FAILED:" if problems else "ok:", title, *(f"\n    {p}" for p in problems), flush=True)


def main():
    folder, off = Path(sys.argv[1]), "off" in sys.argv[2:]
    a, b, no, d, ask = (Caller(n) for n in TONES)

    def plain(caller: Caller, called: Caller, number: str = "", seconds: float = 2):
        call = caller.call(number or called.user)
        time.sleep(seconds)
        caller.bye(call)
        called.taken()

    plain(a, b)
    expect(folder, "a call", [] if off else [("1095", 2), ("1096", 2)])
    if off:
        sys.exit(failed)
    plain(a, no)
    expect(folder, "a call to never", [], ("1097",))
    plain(no, b)
    expect(folder, "a call from never", [], ("1097",))

    b.refuses = "ring"
    plain(a, d, "2100")
    expect(folder, "a ring group", [("1095", 2), ("1098", 2)])
    b.refuses = ""
    plain(a, b, "2200")
    expect(folder, "a queue", [("1095", 2), ("1096", 2)])
    plain(a, b, "2201")
    expect(folder, "a queue with never", [], ("queue",))

    # b asks d first (that is a recorded call too), then hands a over.
    call = a.call("1096")
    first = b.taken()
    time.sleep(1)
    second = b.call("1098")
    time.sleep(2)
    b.attended(first, second, "1098")
    time.sleep(2)
    a.bye(call)
    d.taken()
    expect(
        folder,
        "attended transfer",
        [("1095", 2), ("1095", 3), ("1096", 2), ("1096", 3), ("1098", 2), ("1098", 2)],
    )

    # To never, and from there to d: silent in between.
    call = a.call("1096")
    first = b.taken()
    time.sleep(1)
    second = b.call("1097")
    time.sleep(1)
    b.attended(first, second, "1097")
    time.sleep(2)
    first = no.taken()
    second = no.call("1098")
    time.sleep(1)
    no.attended(first, second, "1098")
    time.sleep(2)
    a.bye(call)
    d.taken()
    expect(
        folder,
        "attended transfer to never and on",
        [("1095", 2), ("1095", 2), ("1096", 2), ("1098", 2)],
        ("1097", "1097", "1097"),
    )

    # The caller hands the called one over.
    first = a.call("1096")
    time.sleep(1)
    second = a.call("1097")
    time.sleep(1)
    a.attended(first, second, "1097")
    time.sleep(2)
    b.bye(b.taken())
    no.taken()
    expect(folder, "the caller transfers to never", [("1095", 2), ("1096", 2)], ("1097", "1097"))

    call = a.call("1096")
    time.sleep(1)
    b.blind(b.taken(), "1097")
    time.sleep(2)
    no.blind(no.taken(), "1098")
    time.sleep(2)
    a.bye(call)
    d.taken()
    expect(
        folder,
        "blind transfer to never and on",
        [("1095", 1), ("1095", 2), ("1096", 1), ("1098", 2)],
        ("1097",),
    )

    # The caller sends the called one on.
    call = a.call("1096")
    time.sleep(1)
    a.blind(call, "1098")
    time.sleep(2)
    b.bye(b.taken())
    d.taken()
    expect(
        folder,
        "blind transfer by the caller",
        [("1095", 1), ("1096", 1), ("1096", 2), ("1098", 2)],
    )

    # Handed over while the other phone still rings.
    for target, never in ((d, ()), (no, ("1097",))):
        target.refuses = "ring"
        call = a.call("1096")
        first = b.taken()
        time.sleep(1)
        second, answer = b.invite(target.user)
        time.sleep(0.5)
        b.attended(first, second | {"to": header(answer, "To")}, target.user)
        time.sleep(1)
        target.pick_up()
        time.sleep(2)
        a.bye(call)
        target.taken()
        after = [] if never else [("1095", 2), ("1098", 2)]
        parts = [("1095", 1.5), ("1096", 1.5), *after]
        expect(folder, f"transfer while {target.user} rings", parts, never)

    # On request: nothing until *1, and nothing after the second *1.
    call = a.call("1099")
    time.sleep(1)
    a.press("*1")  # not its key
    time.sleep(1)
    ask.press("*1")
    time.sleep(2)
    ask.press("*1")
    time.sleep(1)
    a.bye(call)
    ask.taken()
    expect(folder, "on request", [("1095", 2.3), ("1099", 2.3)])

    # The other side has no key, also when it is the one that was called.
    call = ask.call("1095")
    time.sleep(0.5)
    a.press("*1")
    time.sleep(1)
    ask.bye(call)
    a.taken()
    expect(folder, "on request, by the other side", [])

    # Without a fresh sign of the API (disk full, or the API is down) nothing new begins.
    os.utime(folder / "on", (0, 0))
    plain(a, b)
    expect(folder, "no room", [])
    os.utime(folder / "on")
    for phone in (a, b, no, d, ask):
        phone.register(0)
    sys.exit(failed)


if __name__ == "__main__":
    main()

"""The survey after a call in a queue with real phones (SIP, audio and keys), for the smoke test:
who gets it, what they hear, and what is in the queue log. Needs the configuration "survey" of
render_config.py. Every case has an outside caller, a queue and agents of its own, so all of them
run at the same time and many calls end together.

Usage: survey.py sounds <folder>       writes the prompts, each with a tone of its own
       survey.py <folder of the recordings> <command that runs the SQL given as last argument...>
"""

import math
import subprocess
import sys
import threading
import time
import wave
from array import array
from pathlib import Path

from recording import TONES, Caller, ulaw
from sip_phone import Phone

PROMPTS = {  # Hz, seconds
    "rpbx-survey-ask": (600, 2.0),
    "rpbx-survey-thanks": (1000, 0.8),
    "rpbx-survey-invalid": (1500, 0.8),
    "vm-goodbye": (2100, 0.8),
}
SAMPLES = {ulaw(x): x for x in range(-32000, 32001, 20)}
STEP = 800  # a tenth of a second


def sounds(folder: Path) -> None:
    for name, (tone, seconds) in PROMPTS.items():
        wave_ = [round(9000 * math.sin(2 * math.pi * tone * i / 8000)) for i in range(int(seconds * 8000))]
        with wave.open(str(folder / f"{name}.wav"), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            out.writeframes(array("h", wave_).tobytes())


def agent(number: str) -> Caller:
    TONES.setdefault(number, 3000)  # none of the prompts
    phone = Caller(number)
    time.sleep(0.5)  # until the queue knows that it is there
    return phone


class Outside(Caller):
    """A caller from outside: a trunk known by its address, without a password."""

    def __init__(self, case: int):
        self.tone = b"\xff" * 160
        self.sound = bytearray()
        Phone.__init__(self, f"0912000{case:04d}", "", f"127.0.1.{case}")

    def _read_rtp(self):
        while True:
            self.sound += self.rtp.recv(2048)[12:]

    def heard(self) -> list[str]:
        """The prompts in the order they were played, as the last word of their names."""
        names: list[str] = []
        for at in range(0, len(self.sound) - STEP + 1, STEP):
            part = [SAMPLES.get(b, 0) for b in self.sound[at : at + STEP]]
            name = ""
            for prompt, (tone, _) in PROMPTS.items():
                k = 2 * math.pi * tone / 8000
                cos = sum(x * math.cos(k * i) for i, x in enumerate(part))
                sin = sum(x * math.sin(k * i) for i, x in enumerate(part))
                if math.hypot(cos, sin) / STEP > 2500:
                    name = prompt.rsplit("-", 1)[1]
            names.append(name)
        # Two steps in a row: the edge of a tone is not clean.
        kept = [a if a == b else "" for a, b in zip(names, names[1:], strict=False)]
        return [b for a, b in zip(["", *kept], kept, strict=False) if b and a != b]


def wait_end(phone: Caller, seconds: float) -> float:
    """Seconds until the PBX ended the call."""
    start = time.monotonic()
    while not phone.ended and time.monotonic() - start < seconds:
        time.sleep(0.02)
    return time.monotonic() - start


failed: list[str] = []
events: dict[str, list[str]] = {}


def check(title: str, ok: bool, found: object = "") -> None:
    if not ok:
        failed.append(title)
        print(f"FAILED: {title}: {found}", flush=True)


def taken(phone: Caller, seconds: float = 20) -> dict:
    for _ in range(int(seconds / 5)):
        if dialog := phone.taken():
            return dialog
    raise RuntimeError(f"{phone.user} got no call")


def talk(case: int, number: str = "") -> tuple[Outside, Caller, dict, dict]:
    """Outside caller ``case`` in queue 22<case>, where 11<case> picked up."""
    caller, member = Outside(case), agent(f"11{case:02d}")
    call = caller.call(number or f"55{case:02d}")
    got = taken(member)
    time.sleep(1)
    caller.sound.clear()
    return caller, member, call, got


def keys(case: int, title: str, hears: list[str], score: str, *presses: tuple[float, str]) -> None:
    """The agent hangs up; the caller presses keys, each so many seconds after the one before."""
    caller, member, _, got = talk(case)
    member.bye(got)
    for wait, key in presses:
        time.sleep(wait)
        caller.press(key)
    wait_end(caller, 25)
    check(title, caller.ended and caller.heard() == hears, caller.heard())
    events[caller.user] = [f"RPBXSURVEYON|22{case:02d}|11{case:02d}|",
                           f"RPBXSURVEY|22{case:02d}|11{case:02d}|{score}"]  # fmt: skip


def no_survey(caller: Caller, title: str, logged: list[str]) -> None:
    after = wait_end(caller, 5)
    check(title, after < 1.5, f"ended after {after:.1f} s")
    if isinstance(caller, Outside):
        check(title, caller.heard() == [], caller.heard())
        events[caller.user] = logged


def hangs_up() -> None:
    caller, member, call, got = talk(6)
    member.bye(got)
    time.sleep(1.5)
    caller.bye(call)
    events[caller.user] = ["RPBXSURVEYON|2206|1106|", "RPBXSURVEY|2206|1106|none"]


def customer_first() -> None:
    caller, _, call, _ = talk(7)
    caller.bye(call)
    events[caller.user] = ["RPBXSURVEYON|2207|1107|"]


def colleague() -> None:
    caller, member = agent("1120"), agent("1108")
    caller.call("2208")
    got = taken(member)
    time.sleep(1)
    member.bye(got)
    no_survey(caller, "a colleague calls the queue", [])


def blind() -> None:
    other = agent("1121")
    caller, member, _, got = talk(9)
    member.blind(got, "1121")
    got = taken(other)
    time.sleep(1)
    other.bye(got)
    no_survey(caller, "blind transfer", ["RPBXSURVEYON|2209|1109|"])


def attended() -> None:
    other = agent("1122")
    caller, member, _, got = talk(10)
    second = member.call("1122")
    got2 = taken(other)
    member.attended(got, second, "1122")
    time.sleep(1.5)
    other.bye(got2)
    no_survey(caller, "attended transfer", ["RPBXSURVEYON|2210|1110|"])


def other_queue() -> None:
    other = agent("1112")
    caller, member, _, got = talk(11)
    member.blind(got, "2212")
    got = taken(other)
    time.sleep(1)
    caller.sound.clear()
    other.bye(got)
    time.sleep(1)
    caller.press("2")
    wait_end(caller, 10)
    check("transfer to another queue", caller.heard() == ["ask", "thanks"], caller.heard())
    events[caller.user] = ["RPBXSURVEYON|2211|1111|", "RPBXSURVEYON|2212|1112|",
                           "RPBXSURVEY|2212|1112|2"]  # fmt: skip


def switched_off() -> None:
    caller, member, _, got = talk(13)
    member.bye(got)
    no_survey(caller, "a queue without a survey", [])


def failed_transfer() -> None:
    caller, member, _, got = talk(14)
    member.blind(got, "1999")
    time.sleep(1)
    check("failed transfer: the agent keeps the call", not member.ended and not caller.ended)
    caller.sound.clear()
    member.bye(got)
    time.sleep(1)
    caller.press("1")
    wait_end(caller, 10)
    check("failed transfer", caller.heard() == ["ask", "thanks"], caller.heard())
    events[caller.user] = ["RPBXSURVEYON|2214|1114|", "RPBXSURVEY|2214|1114|1"]


def next_call() -> None:
    """The agent is free while the survey still plays, and gets the next call as soon as in a queue
    without a survey (17, 18); 15 and 17 rest 3 s after a call."""
    waits = {}

    def one(case: int) -> None:
        caller, member, call, got = talk(case)
        following = Outside(case + 20)
        member.bye(got)
        start = time.monotonic()
        rings = threading.Thread(target=following.call, args=(f"55{case:02d}",))
        rings.start()
        got = taken(member)
        waits[case] = time.monotonic() - start
        if case < 17:
            check("next call: the survey still plays", not caller.ended)
        rings.join()
        member.bye(got)
        if not caller.ended:
            caller.bye(call)
        wait_end(following, 1)

    run([lambda n=n: one(n) for n in (15, 16, 17, 18)])
    check("the next call comes as without a survey", abs(waits[16] - waits[18]) < 1.2, waits)
    check("the rest as without a survey", waits[15] >= 3 and abs(waits[15] - waits[17]) < 1.2, waits)
    print("next call after", {case: round(wait, 1) for case, wait in sorted(waits.items())})


def run(cases: list) -> None:
    def guarded(case) -> None:
        try:
            case()
        except (Exception, SystemExit) as exc:
            check("a case stopped", False, repr(exc))

    threads = [threading.Thread(target=guarded, args=(case,)) for case in cases]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def main() -> None:
    if sys.argv[1] == "sounds":
        return sounds(Path(sys.argv[2]))
    folder, sql = Path(sys.argv[1]), sys.argv[2:]
    run([
        lambda: keys(1, "a score after the sentence", ["ask", "thanks"], "4", (3.5, "4")),
        lambda: keys(2, "a score during the sentence", ["ask", "thanks"], "5", (1.2, "5")),
        lambda: keys(3, "a wrong key, then a score", ["ask", "invalid", "thanks"], "3",
                     (1.2, "9"), (2, "3")),
        lambda: keys(4, "two wrong keys", ["ask", "invalid", "goodbye"], "none",
                     (1.2, "#"), (2, "0")),
        lambda: keys(5, "no key", ["ask", "goodbye"], "none"),
        hangs_up, customer_first, colleague, blind, attended, other_queue, switched_off,
        failed_transfer, next_call,
    ])  # fmt: skip
    time.sleep(2)
    out = subprocess.run(
        [*sql, "select c.rpbx_from, q.event, substr(q.queuename, 6), q.agent, coalesce(q.data1,"
         " split_part(q.data, '|', 1), '') from queue_log q join (select distinct uniqueid,"
         " rpbx_from from cdr) c on c.uniqueid = q.callid where q.event like 'RPBXSURVEY%'"
         " order by q.id"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    logged: dict[str, list[str]] = {number: [] for number in events}
    for line in out.splitlines():
        number, event = line.split("|", 1)
        if number in logged:
            logged[number].append(event)
    for number, want in sorted(events.items()):
        check(f"queue log of {number}", logged[number] == want, logged[number])
    check("nothing of colleagues", not any(n.startswith("1") for n in out.splitlines()), out)
    # The conversations here are short; a survey in a recording would make it longer.
    lengths = [p.stat().st_size / 32000 for p in (folder / "done").glob("*.sln16")]
    check("recordings end with the conversation", lengths and max(lengths) < 4, sorted(lengths)[-3:])
    for path in (folder / "done").iterdir():
        path.unlink()
    print("survey:", "FAILED" if failed else f"ok, {len(events)} calls")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()

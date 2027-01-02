"""Who may call an extension, with real phones (SIP, audio and keys), for the smoke test. Needs the
configuration "callers" of render_config.py:

  1201  only 1202 and 1203 may call; everybody else goes to 1202
  1205  only 1202 may call, and calls from outside; everybody else goes to its voicemail
  1206  only 1202 may call; everybody else goes to 1207, where the same callers go to 1206
  1202, 1203, 1204 and 1208: everybody may call
  groups 2100 (1201 and 1204 together), 2101 (1201, then 1203), 2102 (1201, then the fallback 1204)
  menu 2000: 5 = 1201, direct dialling, fallback 1201; queue 2200: nobody there, fallback 1201
  outside callers reach 1201, menu 2000, 1205, 2100, 2200, 1206 and 1204 as 5501 to 5507

Usage: callers.py <command that runs the SQL given as last argument...>
"""

import subprocess
import sys
import time

from recording import TONES, Caller
from sip_phone import Phone, dial, header

failed: list[str] = []


class Desk(Caller):
    """A phone that notes that it was called. It answers, or only rings (``refuses``)."""

    forward = ""  # sends its calls on to this number by itself (302)
    rang = False

    def __init__(self, number: str):
        TONES.setdefault(number, 3000)
        super().__init__(number)

    def reply(self, msg: str, status: str, tag: str = "", body: str = ""):
        if msg.startswith("INVITE"):
            self.rang = True
            if self.forward:
                status = "302 Moved Temporarily"
        super().reply(msg, status, tag, body)

    @property
    def contact(self) -> str:
        return f"<sip:{self.forward}@127.0.0.1>" if self.forward else super().contact


class Outside(Desk):
    """A caller from outside: a trunk known by its address, without a password."""

    def __init__(self, number: str, address: str = "127.0.1.1"):
        self.tone = b"\xff" * 160
        Phone.__init__(self, number, "", address)


desks = {n: Desk(n) for n in ("1201", "1202", "1203", "1204", "1205", "1206", "1207", "1208")}
boss, secretary, friend, other = (desks[n] for n in ("1201", "1202", "1203", "1204"))
out = Outside("09120000001")


def start(*only_ring: Desk) -> None:
    """All phones are free again."""
    time.sleep(0.3)
    for phone in (*desks.values(), out):
        phone.ringing, phone.media, phone.rang, phone.ended = None, None, False, False
        phone.refuses = "ring" if phone in only_ring else ""
        while not phone.inbox.empty():
            phone.inbox.get()


def rung(seconds: float = 1.2) -> set[str]:
    time.sleep(seconds)
    return {n for n, phone in desks.items() if phone.rang}


def check(title: str, found: object, wanted: object) -> None:
    if found != wanted:
        failed.append(title)
    print(f"{'ok' if found == wanted else 'FAILED'}: {title}: {found}", flush=True)


def hang_up(*calls: tuple[Desk, dict | None]) -> None:
    """Whoever is still in a call ends it."""
    for phone, dialog in calls:
        if dialog and not phone.ended:
            phone.bye(dialog)
    time.sleep(0.3)


def calls(title: str, caller: Desk, number: str, wanted: set[str]) -> None:
    """A call to one phone, which answers."""
    start()
    dialog = caller.call(number)
    check(title, rung(0.5), wanted)
    hang_up((caller, dialog))


def refused(title: str, caller: Desk, number: str) -> None:
    start()
    _, early, answer = dial(caller, number)
    check(title, (answer.split()[1], early, rung(0.2)), ("403", "183", set()))


def rings(title: str, caller: Desk, number: str, wanted: set[str]) -> None:
    """A call to several phones: all only ring, then one of them answers."""
    start(*desks.values())
    dialog, answer = caller.invite(number)
    found = rung()
    check(title, found, wanted)
    if found:
        desks[min(found)].pick_up()
        while not answer.startswith("SIP/2.0 2"):
            answer = caller.wait(r"SIP/2\.0 (?!100)", 10)
        caller.ack(dialog, answer)
        hang_up((caller, dialog))


def handed(title: str, who: Desk, number: str, wanted: set[str], press: str = "") -> None:
    """An outside caller talks to ``who``, who hands them over to the number (blind)."""
    start()
    call = out.call("5507" if who is other else "5501")
    got = who.taken()
    time.sleep(0.5)
    for phone in desks.values():
        phone.rang = False
    who.blind(got, number)
    if press:
        time.sleep(0.4)
        out.press(press)
    check(title, rung(), wanted)
    hang_up((out, call))


def asked_first(title: str, who: Desk, number: str, wanted: set[str], press: str = "") -> None:
    """The same, but ``who`` calls the number first (attended)."""
    start()
    call = out.call("5507" if who is other else "5501")
    got = who.taken()
    time.sleep(0.5)
    for phone in desks.values():
        phone.rang = False
    second = who.call(number)
    time.sleep(0.3)
    who.attended(got, second, number)
    if press:
        time.sleep(0.4)
        out.press(press)
    check(title, (rung(1.8), out.ended), (wanted, False))
    hang_up((out, call))


def old_right_is_gone() -> None:
    """Handed over by the secretary once, then by somebody else into a menu."""
    start()
    call = out.call("5501")
    secretary.blind(secretary.taken(), "1204")
    got = other.taken()
    time.sleep(0.5)
    secretary.rang = other.rang = False
    second = other.call("2000")
    time.sleep(0.2)
    other.attended(got, second, "2000")
    time.sleep(0.4)
    out.press("5")
    check("an earlier transfer by the secretary gives no right later", rung(), {"1202"})
    hang_up((out, call))


def wrong_number() -> None:
    """1201 hands 1204 over to a number that does not exist: 1201 gets the call back."""
    start()
    dialog = boss.call("1204")
    got = other.taken()
    time.sleep(0.5)
    second, answer = boss.invite("1599")  # hears the message, early media
    time.sleep(0.5)
    boss.attended(dialog, second | {"to": header(answer, "To")}, "1599")
    check("a call handed over to a wrong number comes back", rung(6), {"1201", "1204"})
    hang_up((other, got))


def main(query: list[str]) -> None:
    time.sleep(1)
    calls("1202 may call", secretary, "1201", {"1201"})
    calls("1203 may call", friend, "1201", {"1201"})
    calls("an extension without a rule", other, "1202", {"1202"})
    calls("anybody else reaches the secretary", other, "1201", {"1202"})
    calls("a call from outside reaches the secretary", out, "5501", {"1202"})
    calls("outside calls may have a way of their own", out, "5503", {"1205"})
    calls("anybody else: voicemail", other, "1205", set())
    refused("two places in a circle: one step, then the announcement", other, "1206")

    liar = Outside("1202", "127.0.1.2")
    refused("a false caller ID from outside", liar, "5506")
    original = other.new_dialog
    other.new_dialog = lambda n: original(n) | {"from": original(n)["from"].replace("<", '"1202" <')}
    calls("a false name from a phone", other, "1201", {"1202"})
    other.new_dialog = original

    rings("group, allowed: all members", secretary, "2100", {"1201", "1204"})
    rings("group, not allowed: the others", desks["1208"], "2100", {"1204"})
    rings("group, from outside: the others", out, "5504", {"1204"})
    rings("group, one after another, allowed", secretary, "2101", {"1201"})
    rings("group, one after another, not allowed", other, "2101", {"1203"})
    rings("group without another member: the fallback", desks["1208"], "2102", {"1204"})

    calls("fallback of a queue, allowed", secretary, "2200", {"1201"})
    calls("fallback of a queue, not allowed", other, "2200", {"1202"})
    calls("fallback of a queue, from outside", out, "5505", {"1202"})
    for title, caller, number, keys, wanted in (
        ("menu key, allowed", friend, "2000", "5", {"1201"}),
        ("menu key, not allowed", other, "2000", "5", {"1202"}),
        ("menu key, from outside", out, "5502", "5", {"1202"}),
        ("direct dialling in a menu, allowed", friend, "2000", "1201", {"1201"}),
        ("direct dialling in a menu, from outside", out, "5502", "1201", {"1202"}),
        ("fallback of a menu, not allowed", other, "2000", "", {"1202"}),
    ):
        start()
        dialog = caller.call(number)
        time.sleep(0.3)
        if keys:
            caller.press(keys)
        check(title, rung(3.5 if not keys else 1), wanted)
        hang_up((caller, dialog))

    handed("the secretary hands over", secretary, "1201", {"1201"})
    handed("somebody else hands over", other, "1201", {"1202"})
    handed("the secretary hands over to a queue with this fallback", secretary, "2200", {"1201"})
    handed("the secretary hands over to a menu: the caller chooses", secretary, "2000", {"1202"}, "5")
    asked_first("the secretary asks first", secretary, "1201", {"1201"})
    asked_first("somebody else asks first", other, "1201", {"1202"})
    asked_first("the secretary asks first, a menu", secretary, "2000", {"1202"}, "5")
    old_right_is_gone()
    wrong_number()

    desks["1208"].forward = "1201"
    calls("a phone that sends its calls on by itself", other, "1208", {"1208", "1202"})
    desks["1208"].forward = ""

    time.sleep(1)
    sql = (
        "select distinct c.rpbx_from, q.agent, q.data1 from queue_log q join cdr c on c.uniqueid = "
        "q.callid where q.event = 'RPBXREDIRECTED' order by 1, 2, 3"
    )
    log = subprocess.run([*query, sql], check=True, capture_output=True, text=True).stdout.split()
    wanted = {"1204|1201|1202", "1204|1205|voicemail", "1204|1206|1207", "1204|1207|announcement",
              "09120000001|1201|1202", "1202|1206|1207", "1202|1207|announcement"}  # fmt: skip
    check("the queue log tells from where and where to", wanted - set(log), set())
    if failed:
        sys.exit(f"{len(failed)} failed: {failed}")


if __name__ == "__main__":
    main(sys.argv[1:])

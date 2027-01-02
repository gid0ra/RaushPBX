"""Render generated Asterisk config with the real generator (rpbx.asterisk.render) for the
smoke test. Usage: render_config.py <out dir> <scenario> [trunk password]

Scenarios (the test provider is tests/trunksim on 127.0.0.1:5090, account 9000):
  trunk   registration trunk "sim"
  routes  + IP trunk "bad" (caller ID 666, refused by the provider) and route "outside":
          9 + number over bad, then sim (caller ID 02155550000)
  limits  as routes, plus at most 1 call on sim and 1 outside call in total
  inbound          extensions 1098, 1099; 02155550000 -> 1099, other numbers -> 1098
  inbound-refuse   as inbound, without a default destination
  nat     as trunk, with the public (NAT) address 203.0.113.7
  record  as trunk, with extension 1098 armed to record sound 7 by phone (*77)
  menu    as trunk, extensions 1098, 1099; menu 2000: key 1 -> 1099, direct dial on, 2 tries
          of 1 s, then menu 2001 (1 try, then hang up); ring groups 2100 (1098 and 1099
          together, then hang up) and 2101 (1098, then 1099, then menu 2001); queue 2200
          (1098, 1099; then menu 2001); music 5 for the queue and for calls on hold
  voicemail        as trunk, extension 1098 with voicemail (PIN 1234), 1099 without;
                   02155550009 -> voicemail of 1098
  networks         as cisco, phone networks 127.0.1.0/24 and 127.0.2.0/24 only
  waiting          as trunk, extensions 1097, 1098 and 1099; 1099 has call waiting off
  messages         as trunk, extensions 1096 (voicemail) to 1099, callers hear why a call failed;
                   ring group 2100 (1099, then 1097); route 9 over sim, at most 1 call
  recording        extensions 1095 to 1099, calls are recorded, but never those of 1097; 1099 on
                   request (*1); ring group 2100 (1096, 1098); queues 2200 (1096) and 2201
                   (1096), which is never recorded
  survey           for survey.py, in the voice xx_test: outside callers (IP
                   trunks at 127.0.1.1 to .40) reach queue 22xx as 55xx, where 11xx answers; all
                   queues but 2213, 2217 and 2218 have a survey, in 2215 and 2217 agents
                   rest 3 s after a call, 2201 and 2202 are recorded
  callers          for callers.py, which tells who may call whom
  recording-off    the same with the main switch off and no rules
  cisco   as trunk, extension 1096 used by a Cisco 79xx phone (no force_rport), 1097 not
"""

import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from rpbx.asterisk.render import (
    RenderedCallers,
    RenderedDest,
    RenderedExtension,
    RenderedGroup,
    RenderedInbound,
    RenderedMenu,
    RenderedMusic,
    RenderedPlace,
    RenderedQueue,
    RenderedRecording,
    RenderedRoute,
    RenderedSchedule,
    RenderedTrunk,
    RoutePattern,
    RouteTrunk,
    call_recording,
    render,
)

SIM_PASSWORD = "SimTrunk-Pass-123"


def main() -> None:
    out, scenario = Path(sys.argv[1]), sys.argv[2]
    password = sys.argv[3] if len(sys.argv) > 3 else SIM_PASSWORD
    sim = RenderedTrunk(
        name="sim",
        type="registration",
        host="127.0.0.1",
        port=5090,
        username="9000",
        auth_username=None,
        password=password,
        from_user=None,
        from_domain=None,
        codecs="alaw,ulaw",
    )
    trunks, routes, max_outbound = [sim], [], None
    exts, inbound, inbound_default, recording, menus = [], [], None, None, []
    schedules, groups, queues, calls = [], [], [], None
    if scenario in ("routes", "limits"):
        # Same account, so the provider's challenge is answered; caller ID 666 is refused.
        trunks.append(
            RenderedTrunk(
                name="bad",
                type="ip",
                host="127.0.0.1",
                port=5090,
                username="9000",
                auth_username=None,
                password=SIM_PASSWORD,
                from_user=None,
                from_domain=None,
                codecs="alaw,ulaw",
            )
        )
        limit = 1 if scenario == "limits" else None
        routes.append(
            RenderedRoute(
                "outside",
                (RoutePattern("9", "X."),),
                (RouteTrunk("bad", "666"), RouteTrunk("sim", "02155550000", limit)),
            )
        )
        max_outbound = limit
    elif scenario in ("inbound", "inbound-refuse"):
        exts = [
            RenderedExtension(n, f"Smoke {n}", f"Smoke{n}Password-123")
            for n in ("1098", "1099")
        ]
        inbound = [
            RenderedInbound("02155550000", RenderedDest("extension", "1099")),
            RenderedInbound("02155550001", RenderedDest("menu", "2000")),
        ]
        menus = [
            RenderedMenu(
                "2000", None, None, 1, 1, False, (), RenderedDest("extension", "1098")
            )
        ]
        inbound_default = (
            RenderedDest("extension", "1098") if scenario == "inbound" else None
        )
        # Office hours in Tehran: 1 always open, 2 open but today is a holiday, 3 open
        # only on the other weekdays. Open -> 1099, closed -> 1098.
        tz = "Asia/Tehran"
        now = datetime.now(ZoneInfo(tz))
        days = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
        today = days[(now.weekday() + 1) % 7]
        others = tuple(d for d in days if d != today)
        schedules = [
            RenderedSchedule(1, tz, ((days, "00:00-23:59"),), ()),
            RenderedSchedule(
                2, tz, ((days, "00:00-23:59"),), (now.strftime("%Y%m%d"),)
            ),
            RenderedSchedule(3, tz, ((others, "00:00-23:59"),), ()),
        ]
        inbound += [
            RenderedInbound(
                f"0215555000{2 + n}",
                RenderedDest("extension", "1099"),
                n,
                RenderedDest("extension", "1098"),
            )
            for n in (1, 2, 3)
        ]
    elif scenario == "record":
        exts = [RenderedExtension("1098", "Smoke 1098", "Smoke1098Password-123")]
        recording = RenderedRecording(7, "1098", int(time.time()) + 600, "424242424")
    elif scenario == "menu":
        exts = [
            RenderedExtension(n, f"Smoke {n}", f"Smoke{n}Password-123")
            for n in ("1098", "1099")
        ]
        menus = [
            RenderedMenu(
                "2000", None, None, 1, 2, True,
                (("1", RenderedDest("extension", "1099")), ("#", RenderedDest("hangup"))),
                RenderedDest("menu", "2001"),
            ),
            RenderedMenu("2001", None, None, 1, 1, False, (), RenderedDest("hangup")),
        ]  # fmt: skip
        groups = [
            RenderedGroup("2100", ("1098", "1099"), "ringall", 5, RenderedDest("hangup")),
            RenderedGroup("2101", ("1098", "1099"), "hunt", 5, RenderedDest("menu", "2001")),
        ]
        queues = [
            RenderedQueue("2200", ("1098", "1099"), "rrmemory", 5, 30, 0, 0, True, "always",
                          RenderedDest("menu", "2001"), 5),
        ]  # fmt: skip
    elif scenario == "voice":  # a queue whose member is not there, in a voice that is not English
        exts = [RenderedExtension("1098", "Smoke 1098", "Smoke1098Password-123")]
        queues = [
            RenderedQueue(
                "2201", ("1098",), "ringall", 20, 300, 10, 0, True, "busy", RenderedDest("hangup")
            )
        ]
    elif scenario == "voicemail":
        exts = [
            RenderedExtension("1098", "Smoke, 1098", "Smoke1098Password-123", voicemail_pin="1234"),
            RenderedExtension("1099", "Smoke 1099", "Smoke1099Password-123"),
        ]
        inbound = [RenderedInbound("02155550009", RenderedDest("voicemail", "1098"))]
    elif scenario == "waiting":
        exts = [
            RenderedExtension(
                n, f"Smoke {n}", f"Smoke{n}Password-123", call_waiting=n != "1099"
            )
            for n in ("1097", "1098", "1099")
        ]
    elif scenario == "messages":
        exts = [
            RenderedExtension(
                n, f"Smoke {n}", f"Smoke{n}Password-123", voicemail_pin="1234" if n == "1096" else None
            )
            for n in ("1096", "1097", "1098", "1099")
        ]
        after = RenderedDest("extension", "1097")
        groups = [RenderedGroup("2100", ("1099",), "ringall", 20, after)]
        routes.append(
            RenderedRoute("outside", (RoutePattern("9", "X."),), (RouteTrunk("sim", None, 1),))
        )
    elif scenario in ("cisco", "networks"):
        exts = [
            RenderedExtension("1096", "Smoke Cisco", "Smoke1096Password", fixed_port=True),
            RenderedExtension("1097", "Smoke 1097", "Smoke1097Password"),
        ]
    elif scenario in ("recording", "recording-off"):
        on = scenario == "recording"
        trunks = []
        rules = {"1097": "never", "1099": "ask", "2201": "never"} if on else {}
        exts = [
            RenderedExtension(
                n, f"Smoke {n}", f"Smoke{n}Password-123", call_waiting=n != "1098",
                record=rules.get(n, "default"),
            )
            for n in ("1095", "1096", "1097", "1098", "1099")
        ]  # fmt: skip
        groups = [RenderedGroup("2100", ("1096", "1098"), "ringall", 20, RenderedDest("hangup"))]
        queues = [
            RenderedQueue(
                n, ("1096",), "ringall", 20, 60, 0, 0, True, "off", RenderedDest("hangup"),
                record=rules.get(n, "default"),
            )
            for n in ("2200", "2201")
        ]  # fmt: skip
        calls = call_recording(on, exts, queues)
    elif scenario == "survey":
        trunks = [
            RenderedTrunk(f"out{i}", "ip", f"127.0.1.{i}", 5060, None, None, None, None, None, "ulaw")
            for i in range(1, 41)
        ]
        exts = [
            RenderedExtension(f"11{i:02d}", f"Smoke 11{i:02d}", f"Smoke11{i:02d}Password-123")
            for i in range(1, 23)
        ]
        queues = [
            RenderedQueue(
                f"22{i:02d}", (f"11{i:02d}",), "ringall", 20, 60, 0, 3 if i in (15, 17) else 0, True,
                "off", RenderedDest("hangup"), survey=i not in (13, 17, 18),
                record="always" if i < 3 else "never" if i == 3 else "default",
            )
            for i in range(1, 19)
        ]  # fmt: skip
        inbound = [RenderedInbound(f"55{q.number[2:]}", RenderedDest("queue", q.number)) for q in queues]
        calls = call_recording(False, exts, queues)
    elif scenario == "callers":
        trunks = [
            RenderedTrunk(f"out{i}", "ip", f"127.0.1.{i}", 5060, None, None, None, None, None, "ulaw")
            for i in (1, 2)
        ]
        ext, secretary = lambda n: RenderedDest("extension", n), RenderedPlace("extension", "1202")
        rules = {
            "1201": RenderedCallers(("1202", "1203"), secretary, secretary),
            "1205": RenderedCallers(("1202",), RenderedPlace("voicemail"), None),
            "1206": RenderedCallers(("1202",), *[RenderedPlace("extension", "1207")] * 2),
            "1207": RenderedCallers((), *[RenderedPlace("extension", "1206")] * 2),
        }
        exts = [
            RenderedExtension(
                n, f"Smoke {n}", f"Smoke{n}Password-123", callers=rules.get(n),
                voicemail_pin="1234" if n == "1205" else None,
            )
            for n in (f"120{i}" for i in range(1, 9))
        ]  # fmt: skip
        groups = [
            RenderedGroup("2100", ("1201", "1204"), "ringall", 20, RenderedDest("hangup")),
            RenderedGroup("2101", ("1201", "1203"), "hunt", 20, RenderedDest("hangup")),
            RenderedGroup("2102", ("1201",), "ringall", 20, ext("1204")),
        ]
        menus = [RenderedMenu("2000", None, None, 2, 1, True, (("5", ext("1201")),), ext("1201"))]
        queues = [
            RenderedQueue("2200", (), "ringall", 20, 60, 0, 0, True, "off", ext("1201")),
        ]
        targets = (ext("1201"), RenderedDest("menu", "2000"), ext("1205"), RenderedDest("group", "2100"),
                   RenderedDest("queue", "2200"), ext("1206"), ext("1204"))  # fmt: skip
        inbound = [RenderedInbound(f"550{i}", d) for i, d in enumerate(targets, 1)]
    elif scenario not in ("trunk", "nat"):
        sys.exit(f"unknown scenario {scenario}")
    files = render(
        exts,
        trunks,
        ["127.0.0.1", *(t.host for t in trunks if scenario in ("survey", "callers"))],
        routes,
        max_outbound,
        inbound=inbound,
        inbound_default=inbound_default,
        public_address="203.0.113.7" if scenario == "nat" else None,
        recording=recording,
        menus=menus,
        schedules=schedules,
        groups=groups,
        queues=queues,
        phone_networks=(
            ["127.0.1.0/24", "127.0.2.0/24"] if scenario == "networks" else ["127.0.0.0/8"]
        ),
        timezone="Asia/Tehran",
        language="rpbx/voices/xx_test" if scenario in ("voice", "survey") else "en",
        messages=scenario == "messages",
        music=[RenderedMusic(5, ("a" * 32, "b" * 32), any_start=True)] if scenario == "menu" else [],
        hold_music=5 if scenario == "menu" else None,
        calls=calls,
    )
    for name, content in files.items():
        (out / name).write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()

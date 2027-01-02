"""Who may call an extension, in the dialplan. tests/asterisk/callers.py tries it with phones."""

import pytest

from rpbx.asterisk.render import (
    RenderedCallers,
    RenderedDest,
    RenderedExtension,
    RenderedGroup,
    RenderedMenu,
    RenderedPlace,
    render,
)

SECRETARY = RenderedPlace("extension", "1002")
MESSAGE = RenderedPlace("announcement")
HANGUP = RenderedDest("hangup")


def _ext(number: str, callers: RenderedCallers | None = None, **kw) -> RenderedExtension:
    return RenderedExtension(
        number, f"Desk {number}", "Password-of-16-chars", callers=callers, **kw
    )


def _plan(callers: RenderedCallers | None, **kw) -> str:
    groups = [
        RenderedGroup("2100", ("1001", "1003"), "ringall", 20, HANGUP),
        RenderedGroup("2101", ("1003", "1001"), "hunt", 20, HANGUP),
    ]
    menus = [RenderedMenu("2000", None, None, 5, 1, True, (("5", HANGUP),), HANGUP)]
    exts = [_ext("1001", callers, **kw), _ext("1002"), _ext("1003")]
    return render(exts, groups=groups, menus=menus)["extensions_rpbx.conf"]


def _part(plan: str, start: str) -> str:
    """From this line to the next context."""
    return plan[plan.index(start) :].split("\n[", 1)[0]


def test_everybody_changes_nothing():
    plan = _plan(None)
    assert "rpbx-caller" not in plan and "rpbx-not-allowed" not in plan
    assert "exten => 2100,1,Goto(rpbx-group-2100,s,1)\n" in plan
    assert " same => n,Dial(PJSIP/1001&PJSIP/1003,20,U(rpbx-picked-up))\n" in plan


def test_a_rule():
    plan = _plan(RenderedCallers(("1002",), SECRETARY, SECRETARY))
    call = plan[plan.index("exten => 1001,1,") : plan.index("exten => 1002,1,")]
    asks = call.index("Gosub(rpbx-caller,s,1(${CONTEXT},1001))")
    assert asks < call.index("?rpbx-not-allowed,1001,1)") < call.index("Dial(PJSIP/1001")
    may = _part(plan, "[rpbx-callers-1001]")
    assert [line.split(",")[0] for line in may.splitlines() if line.startswith("exten")] == [
        "exten => 1001",
        "exten => 1002",
    ]
    away = _part(plan, "[rpbx-not-allowed]")
    assert "Goto(rpbx-extensions,1002,1)" in away and "n(outside)" not in away
    # Only the restricted member depends on the caller.
    group = _part(plan, "[rpbx-group-2100]")
    assert "Set(RPBX_RING=&PJSIP/1003)" in group and "Dial(${RPBX_RING:1},20," in group
    hunt = _part(plan, "[rpbx-group-2101]")
    assert hunt.index("Dial(PJSIP/1003") < hunt.index("?not1001)") < hunt.index("Dial(PJSIP/1001")
    # Whoever chooses in a menu counts themselves, for keys and for the fallback.
    assert _part(plan, "[rpbx-ivr-2000]").count("Gosub(rpbx-caller,s,1(${CONTEXT}))") == 2
    assert plan.count("[rpbx-caller]\n") == 1


def test_calls_from_outside():
    assert "exten => outside,1," not in _plan(RenderedCallers((), SECRETARY, SECRETARY))
    assert "exten => outside,1," in _plan(RenderedCallers((), SECRETARY, None))
    away = _part(_plan(RenderedCallers((), SECRETARY, MESSAGE)), "[rpbx-not-allowed]")
    assert '"${RPBX_WHO}" = "outside"]?outside' in away
    assert away.index("n(outside)") < away.index("Playback(cannot-complete-as-dialed,noanswer)")


def test_last_place():
    """For a call that was sent on once already."""
    rule = RenderedCallers((), SECRETARY, SECRETARY)
    sound = RenderedPlace("announcement", "7")
    assert _ext("1001", rule).last_place == MESSAGE
    assert _ext("1001", rule, voicemail_pin="1357").last_place == RenderedPlace("voicemail")
    assert _ext("1001", RenderedCallers((), sound, sound)).last_place == sound
    assert "Playback(rpbx/sound-7,noanswer)" in _plan(RenderedCallers((), sound, sound))


@pytest.mark.parametrize(
    ("kind", "target"),
    [("extension", ""), ("extension", "10,1)"), ("extension", "1001\n"), ("voicemail", "1001"),
     ("announcement", "x"), ("hangup", ""), ("extension", "\u06f1\u06f0\u06f0\u06f1")],
)  # fmt: skip
def test_invalid_places(kind, target):
    with pytest.raises(ValueError):
        RenderedPlace(kind, target)


def test_invalid_rules():
    with pytest.raises(ValueError):
        RenderedCallers(("1002,1)",), MESSAGE, MESSAGE)
    with pytest.raises(ValueError):  # no mailbox
        _ext("1001", RenderedCallers((), RenderedPlace("voicemail"), None))
    with pytest.raises(ValueError):  # itself
        _ext("1002", RenderedCallers((), SECRETARY, None))

"""tests/e2e/clean_calls.py removes calls only when they are certainly test calls."""

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

PATH = Path(__file__).parents[1] / "e2e" / "clean_calls.py"
spec = importlib.util.spec_from_file_location("clean_calls", PATH)
clean = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clean)

NOW = datetime(2026, 12, 29, 12)


def at(minutes):
    return NOW + timedelta(minutes=minutes)


def event(minutes, action, target, actor="selftest"):
    return {"at": at(minutes), "actor": actor, "action": action, "target": target}


EVENTS = [
    event(0, "extension.create", "1900"),
    event(0, "extension.create", "1901"),
    event(0, "trunk.create", "e2esim"),
    event(10, "extension.delete", "1900"),
    event(10, "extension.delete", "1901"),
    event(10, "trunk.delete", "e2esim"),
    event(20, "extension.create", "1900", actor="admin"),  # now a real one
    event(20, "extension.create", "1001"),
]


def record(minutes, channel, dstchannel="", extension="", trunk=""):
    return {
        "start": at(minutes),
        "channel": channel,
        "dstchannel": dstchannel,
        "rpbx_extension": extension,
        "rpbx_trunk": trunk,
    }


def is_test(*records):
    return clean.is_test_call(records, clean.windows(EVENTS))


def test_calls_between_test_extensions_and_over_the_test_trunk():
    assert is_test(record(5, "PJSIP/1900-00000001", "PJSIP/1901-00000002", "1900"))
    assert is_test(record(5, "PJSIP/trunk-e2esim-00000001", trunk="trunk-e2esim"))


def test_a_real_party_keeps_the_call():
    assert not is_test(record(5, "PJSIP/1900-00000001", "PJSIP/1001-00000002", "1900"))
    assert not is_test(
        record(5, "PJSIP/1900-00000001", "PJSIP/1901-00000002", "1900"),
        record(5, "PJSIP/1901-00000003", "PJSIP/1001-00000004", "1901"),
    )
    assert not is_test(record(5, "PJSIP/trunk-provider-00000001", "PJSIP/1900-00000002", "1900"))


def test_outside_the_time_of_the_test_the_call_stays():
    assert not is_test(record(-1, "PJSIP/1900-00000001", extension="1900"))
    assert not is_test(record(15, "PJSIP/1900-00000001", extension="1900"))
    assert not is_test(record(25, "PJSIP/1900-00000001", extension="1900"))


def test_nothing_known_about_the_parties():
    assert not is_test(record(5, "Local/2098@internal-00000000;1"))
    assert not is_test(record(5, ""))

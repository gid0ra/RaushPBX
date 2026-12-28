"""When a scheduled backup is due."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from rpbx.backup_jobs import Schedule, Status, due, last_slot

TEHRAN = ZoneInfo("Asia/Tehran")  # UTC+3:30


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.mark.parametrize(
    ("weekday", "now", "slot"),
    [
        (None, "2027-01-01T23:30", "2027-01-01T23:30"),
        (None, "2027-01-01T23:29", "2026-12-31T23:30"),
        # Friday in Tehran begins on Thursday in UTC.
        (4, "2027-01-07T23:29", "2026-12-31T23:30"),
        (4, "2027-01-07T23:30", "2027-01-07T23:30"),
    ],
)
def test_last_slot(weekday, now, slot):
    plan = Schedule(enabled=True, time="03:00", weekday=weekday)
    assert last_slot(plan, at(now), TEHRAN) == at(slot)


def test_due_once_and_after_a_time_without_power():
    plan = Schedule(True, "03:00", None, since="2027-01-01T12:00:00+00:00", passphrase_enc="x")
    assert due(plan, Status(), at("2027-01-01T13:00"), TEHRAN) is None  # that night is over
    slot = due(plan, Status(), at("2027-01-05T10:00"), TEHRAN)
    assert slot == at("2027-01-04T23:30")
    assert due(plan, Status(slot=slot.isoformat()), at("2027-01-05T10:00"), TEHRAN) is None
    plan.enabled = False
    assert due(plan, Status(), at("2027-01-05T10:00"), TEHRAN) is None

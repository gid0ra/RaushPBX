"""Office hours: validation, open/closed rule, Asterisk time ranges."""

from datetime import UTC, datetime

import pytest

from rpbx.errors import AppError
from rpbx.schedules import (
    asterisk_times,
    clean_holidays,
    clean_ranges,
    is_open,
    validate_timezone,
)

WEEK = [{"days": ["sat", "sun", "mon", "tue", "wed"], "start": "08:00", "end": "16:00"}]
THU = [{"days": ["thu"], "start": "08:00", "end": "12:00"}]


def test_clean_ranges_sorts_days():
    ranges = clean_ranges([{"days": ["wed", "sat", "sun"], "start": "00:00", "end": "24:00"}])
    assert ranges == [{"days": ["sun", "wed", "sat"], "start": "00:00", "end": "24:00"}]


@pytest.mark.parametrize(
    ("item", "code"),
    [
        ({"days": [], "start": "08:00", "end": "16:00"}, "schedule.invalid_days"),
        ({"days": ["xyz"], "start": "08:00", "end": "16:00"}, "schedule.invalid_days"),
        ({"days": ["sat", "sat"], "start": "08:00", "end": "16:00"}, "schedule.invalid_days"),
        ({"days": ["sat"], "start": "8:00", "end": "16:00"}, "schedule.invalid_time"),
        ({"days": ["sat"], "start": "24:00", "end": "24:00"}, "schedule.invalid_time"),
        ({"days": ["sat"], "start": "16:00", "end": "08:00"}, "schedule.invalid_time"),
        ({"days": ["sat"], "start": "08:00", "end": "08:00"}, "schedule.invalid_time"),
        ({"days": ["sat"], "start": "08:00", "end": "24:01"}, "schedule.invalid_time"),
        ({"days": ["sat"], "start": "08:00\n", "end": "16:00"}, "schedule.invalid_time"),
        ({"days": ["sat"], "start": "08:00", "end": "16:00\n"}, "schedule.invalid_time"),
        ("sat", "schedule.invalid_ranges"),
    ],
)
def test_clean_ranges_rejects(item, code):
    with pytest.raises(AppError) as err:
        clean_ranges([item])
    assert err.value.code == code


def test_clean_holidays():
    out = clean_holidays([{"date": "2027-03-22", "label": ""}, {"date": "2027-03-21"}])
    assert out == [{"date": "2027-03-21", "label": ""}, {"date": "2027-03-22", "label": ""}]
    for bad, code in [
        ([{"date": "2027-02-30"}], "schedule.invalid_date"),
        ([{"date": "21/03/2027"}], "schedule.invalid_date"),
        ([{"date": "2027-03-21"}, {"date": "2027-03-21"}], "schedule.duplicate_date"),
        ([{"label": "x"}], "schedule.invalid_date"),
    ]:
        with pytest.raises(AppError) as err:
            clean_holidays(bad)
        assert err.value.code == code


def test_timezone():
    assert validate_timezone(" Asia/Tehran ") == "Asia/Tehran"
    with pytest.raises(AppError):
        validate_timezone("Mars/Base")


@pytest.mark.parametrize(
    ("utc", "ranges", "holidays", "expected"),
    [
        # 2027-01-02 is a Saturday; Tehran is UTC+3:30.
        ("2027-01-02T04:29", WEEK, [], False),  # 07:59 in Tehran
        ("2027-01-02T04:30", WEEK, [], True),  # 08:00
        ("2027-01-02T12:29", WEEK, [], True),  # 15:59
        ("2027-01-02T12:30", WEEK, [], False),  # 16:00: the end is not included
        ("2027-01-02T08:00", WEEK, [{"date": "2027-01-02"}], False),  # holiday
        ("2027-01-01T08:00", WEEK, [], False),  # Friday
        ("2027-01-07T07:00", THU, [], True),  # Thursday 10:30
        ("2027-01-02T08:00", [], [], False),
    ],
)
def test_is_open(utc, ranges, holidays, expected):
    now = datetime.fromisoformat(utc).replace(tzinfo=UTC)
    assert is_open(ranges, holidays, "Asia/Tehran", now) is expected


def test_asterisk_times():
    assert asterisk_times("08:00", "16:00") == "08:00-15:59"
    assert asterisk_times("00:00", "24:00") == "00:00-23:59"
    assert asterisk_times("08:30", "08:31") == "08:30-08:30"

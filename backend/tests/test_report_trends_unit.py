"""Weeks and months of the answer rate, in both calendars."""

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import pytest

from rpbx import shamsi
from rpbx.report_trends import _weekdays, spans
from rpbx.reports import Period


@pytest.mark.parametrize("scale", ["weeks", "months"])
@pytest.mark.parametrize("persian", [False, True])
def test_spans_follow_each_other_and_hold_the_last_day(scale, persian):
    day = date(2023, 12, 1)
    while day < date(2028, 5, 1):  # with leap years of both calendars
        found = spans(day, scale, persian)
        assert len(found) == (8 if scale == "weeks" else 12)
        assert found[-1][0] <= day <= found[-1][1]
        for (_, end), (start, _) in pairwise(found):
            assert start == end + timedelta(days=1)
        for first, last in found:
            if scale == "weeks":
                assert first.weekday() == (5 if persian else 0) and (last - first).days == 6
            elif persian:
                assert shamsi.from_gregorian(first)[2] == 1
                assert shamsi.from_gregorian(last + timedelta(days=1))[2] == 1
            else:
                assert first.day == (last + timedelta(days=1)).day == 1
        day += timedelta(days=1)


def test_months_around_nowruz_and_new_year():
    # Nowruz 1405 is 21 March 2026; 1403 was a leap year with 30 Esfand = 20 March 2025.
    months = spans(date(2026, 3, 21), "months", True)
    assert months[-1] == (date(2026, 3, 21), date(2026, 4, 20))
    assert months[-2] == (date(2026, 2, 20), date(2026, 3, 20))
    assert spans(date(2025, 3, 20), "months", True)[-1] == (date(2025, 2, 19), date(2025, 3, 20))
    assert spans(date(2027, 1, 1), "months", False)[-2] == (date(2026, 12, 1), date(2026, 12, 31))
    assert spans(date(2027, 1, 1), "weeks", False)[-1] == (date(2026, 12, 28), date(2027, 1, 3))


def test_only_days_with_data_count_for_the_average():
    period = Period(date(2026, 12, 1), date(2026, 12, 31), "Asia/Tehran")
    today = date(2026, 12, 20)
    # 21:00 UTC is the next day (Tuesday 8 December) in Tehran.
    counts = _weekdays(period, datetime(2026, 12, 7, 21, tzinfo=UTC), today)
    assert sum(counts.values()) == 13 and counts[1] == 1 and counts[2] == 2
    assert sum(_weekdays(period, None, today).values()) == 0

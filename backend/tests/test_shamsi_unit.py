from datetime import date, timedelta

import pytest

from rpbx import shamsi


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(1979, 2, 11), "1357/11/22"),
        (date(2017, 3, 20), "1395/12/30"),  # leap year
        (date(2021, 3, 20), "1399/12/30"),  # leap year
        (date(2021, 3, 21), "1400/01/01"),
        (date(2025, 3, 20), "1403/12/30"),  # leap year
        (date(2025, 3, 21), "1404/01/01"),
        (date(2026, 3, 20), "1404/12/29"),
        (date(2026, 3, 21), "1405/01/01"),
        (date(2026, 9, 22), "1405/06/31"),
        (date(2026, 9, 23), "1405/07/01"),
        (date(2026, 12, 29), "1405/10/08"),
    ],
)
def test_known_days(day, expected):
    assert shamsi.text(day) == expected


def test_every_day_follows_the_one_before():
    day, before = date(1960, 1, 1), None
    while day < date(2100, 1, 1):
        y, m, d = shamsi.from_gregorian(day)
        if before:
            by, bm, bd = before
            next_month = (by, bm + 1, 1) if bm < 12 else (by + 1, 1, 1)
            assert (y, m, d) in ((by, bm, bd + 1), next_month)
            assert d <= 31 and (m <= 6 or d <= 30)
        before, day = (y, m, d), day + timedelta(days=1)

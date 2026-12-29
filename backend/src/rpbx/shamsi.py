"""Shamsi (Jalali) dates, for the Excel files. The panel uses the browser's own calendar."""

from datetime import date

# Leap years follow a cycle of 33 years (right for 1800 to 2256): these places in it are leap.
_LEAP = (1, 5, 9, 13, 17, 22, 26, 30)
_CYCLE = 33 * 365 + len(_LEAP)
_FIRST_YEAR = 1354  # the first of a cycle
_START = date(1975, 3, 21).toordinal()  # its 1 Farvardin


def from_gregorian(day: date) -> tuple[int, int, int]:
    """Year, month and day."""
    cycles, rest = divmod(day.toordinal() - _START, _CYCLE)
    place = 1
    while rest >= (length := 366 if place in _LEAP else 365):
        rest -= length
        place += 1
    year = _FIRST_YEAR + 33 * cycles + place - 1
    if rest < 186:
        return year, rest // 31 + 1, rest % 31 + 1
    rest -= 186
    return year, rest // 30 + 7, rest % 30 + 1


def text(day: date) -> str:
    """As 1405/10/08, which also sorts as text."""
    return "{:04d}/{:02d}/{:02d}".format(*from_gregorian(day))

"""Office hours: weekly time ranges and holidays, in the PBX time zone.

A range is ``{"days": ["sat", "sun", ...], "start": "08:00", "end": "16:00"}``; the end is not
included and may be ``24:00``. A holiday is ``{"date": "2027-03-21", "label": "Nowruz"}`` and
is closed all day. Days use the short English names Asterisk knows (language-neutral keys).
"""

import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo, available_timezones

from rpbx.errors import AppError
from rpbx.trunks import validate_label

DAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
MAX_RANGES = 14
MAX_HOLIDAYS = 100
DEFAULT_TIMEZONE = "Asia/Tehran"

_TIME_RE = re.compile(r"([01][0-9]|2[0-4]):([0-5][0-9])")


def validate_timezone(value: str) -> str:
    value = (value or "").strip()
    if value not in available_timezones():
        raise AppError(422, "settings.invalid_timezone", f"Unknown time zone: {value}")
    return value


def _minutes(value: Any, *, end: bool) -> int:
    m = _TIME_RE.fullmatch(value) if isinstance(value, str) else None
    if m is None:
        raise AppError(422, "schedule.invalid_time", "Time: HH:MM")
    minutes = int(m.group(1)) * 60 + int(m.group(2))
    if minutes > 24 * 60 or (minutes == 24 * 60 and not end):
        raise AppError(422, "schedule.invalid_time", "Time: 00:00-24:00")
    return minutes


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def clean_ranges(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > MAX_RANGES:
        raise AppError(422, "schedule.invalid_ranges", f"At most {MAX_RANGES} time ranges")
    out = []
    for item in value:
        if not isinstance(item, dict):
            raise AppError(422, "schedule.invalid_ranges", "A time range is days, start and end")
        days = item.get("days")
        if (
            not isinstance(days, list)
            or not days
            or any(d not in DAYS for d in days)
            or len(set(days)) != len(days)
        ):
            raise AppError(422, "schedule.invalid_days", f"Days: {', '.join(DAYS)}")
        start, end = _minutes(item.get("start"), end=False), _minutes(item.get("end"), end=True)
        if start >= end:
            raise AppError(422, "schedule.invalid_time", "The start must be before the end")
        # Stored as rebuilt from the parsed minutes, never as sent.
        out.append({"days": sorted(days, key=DAYS.index), "start": _hhmm(start), "end": _hhmm(end)})
    return out


def clean_holidays(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list) or len(value) > MAX_HOLIDAYS:
        raise AppError(422, "schedule.invalid_holidays", f"At most {MAX_HOLIDAYS} holidays")
    out: dict[str, dict[str, str]] = {}
    for item in value:
        try:
            day = date.fromisoformat(item["date"]).isoformat()
        except (TypeError, KeyError, ValueError):
            raise AppError(422, "schedule.invalid_date", "Date: YYYY-MM-DD") from None
        if day in out:
            raise AppError(422, "schedule.duplicate_date", f"{day} is given twice")
        label = (item.get("label") or "").strip()
        out[day] = {"date": day, "label": validate_label(label) if label else ""}
    return [out[d] for d in sorted(out)]


def is_open(ranges: list[dict[str, Any]], holidays: list[dict[str, str]], tz: str,
            now: datetime | None = None) -> bool:  # fmt: skip
    """The same rule as the dialplan: closed on holidays, else open inside a range."""
    local = (now or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(tz))
    if any(h["date"] == local.date().isoformat() for h in holidays):
        return False
    day = DAYS[(local.weekday() + 1) % 7]  # Python: Monday = 0
    minute = local.hour * 60 + local.minute
    return any(
        day in r["days"]
        and _minutes(r["start"], end=False) <= minute < _minutes(r["end"], end=True)
        for r in ranges
    )


def asterisk_times(start: str, end: str) -> str:
    """Asterisk includes the end minute: 08:00-16:00 is rendered as 08:00-15:59."""
    return f"{_hhmm(_minutes(start, end=False))}-{_hhmm(_minutes(end, end=True) - 1)}"

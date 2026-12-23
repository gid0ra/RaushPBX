"""Call queues: validation (members and the in-use checks are shared with ring groups, see
rpbx.ring_groups)."""

import re

from rpbx.errors import AppError

QUEUE_MIN = 2200
QUEUE_MAX = 2299
# app_queue strategies offered in the panel.
STRATEGIES = ("ringall", "linear", "rrmemory", "leastrecent", "fewestcalls", "random")
RING_TIME = (5, 120)
MAX_WAIT = (10, 3600)
MAX_CALLERS = (0, 100)
WRAPUP_TIME = (0, 300)

_DIGITS_RE = re.compile(r"^[0-9]{1,8}\Z")


def validate_number(value: str) -> str:
    value = (value or "").strip()
    if not _DIGITS_RE.match(value) or not QUEUE_MIN <= int(value) <= QUEUE_MAX:
        raise AppError(422, "queue.invalid_number", f"Queue number: {QUEUE_MIN}-{QUEUE_MAX}")
    return value


def validate_strategy(value: str) -> str:
    if value not in STRATEGIES:
        raise AppError(422, "queue.invalid_strategy", f"Strategy: {', '.join(STRATEGIES)}")
    return value


def validate_range(field: str, value: int, bounds: tuple[int, int]) -> int:
    low, high = bounds
    if type(value) is not int or not low <= value <= high:
        raise AppError(422, f"queue.invalid_{field}", f"{field.replace('_', ' ')}: {low}-{high}")
    return value

"""Processor, memory and data disk of the server, for the dashboard.

Read without any rights: /proc/stat and /proc/meminfo show the whole server inside a container
too, and the disk is asked for a directory of RPBX_DATA_DIR that the API has anyway. What cannot be
read is None, never 0.
"""

import asyncio
import os
import shutil
import time
from pathlib import Path
from typing import Literal

DISK_WARNING = 80.0  # per cent used; above it a warning,
DISK_CRITICAL = 90.0  # above this a serious one

DiskLevel = Literal["ok", "warning", "critical"]

_FIRST_WAIT = 0.3  # seconds between the two readings when there is no recent one
_MIN_AGE, _MAX_AGE = 1.0, 60.0


def cpu_times(stat: str) -> tuple[int, int] | None:
    """(busy, total) ticks since the start of the server, from the text of /proc/stat."""
    first = stat.split("\n", 1)[0].split()
    if len(first) < 6 or first[0] != "cpu":
        return None
    try:
        # user nice system idle iowait irq softirq steal; guest times are part of user and nice.
        ticks = [int(v) for v in first[1:9]]
    except ValueError:
        return None
    total = sum(ticks)
    return total - ticks[3] - ticks[4], total


def memory(meminfo: str) -> dict[str, int] | None:
    """{"total", "used"} in bytes from /proc/meminfo; memory for caches counts as free."""
    values = {}
    for line in meminfo.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            number = rest.split()[0] if rest.split() else ""
            if number.isdigit():
                values[key] = int(number) * 1024
    if len(values) < 2 or values["MemTotal"] <= 0:
        return None
    return {
        "total": values["MemTotal"],
        "used": max(values["MemTotal"] - values["MemAvailable"], 0),
    }


def disk_level(percent: float) -> DiskLevel:
    if percent > DISK_CRITICAL:
        return "critical"
    return "warning" if percent > DISK_WARNING else "ok"


def disk(path: str) -> dict | None:
    """Use of the disk with ``path``, counted like df: space kept for root is not free."""
    if not path:
        return None
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    room = usage.used + usage.free
    if room <= 0:
        return None
    percent = usage.used * 100 / room
    return {
        "total": usage.total,
        "used": usage.used,
        "free": usage.free,
        "percent": round(percent, 1),
        "level": disk_level(percent),
    }


class ServerMonitor:
    """The use of the processor is the difference between two readings, so the last one is kept."""

    def __init__(self, data_dir: str, proc: Path = Path("/proc")) -> None:
        self._data_dir = data_dir
        self._proc = proc
        self._last: tuple[float, int, int] | None = None

    def _read(self, name: str) -> str:
        try:
            return (self._proc / name).read_text()
        except OSError:
            return ""

    async def _cpu_percent(self) -> float | None:
        before = self._last
        if before is None or not _MIN_AGE <= time.monotonic() - before[0] <= _MAX_AGE:
            times = cpu_times(self._read("stat"))
            if times is None:
                return None
            before = (time.monotonic(), *times)
            await asyncio.sleep(_FIRST_WAIT)
        now = cpu_times(self._read("stat"))
        if now is None:
            return None
        self._last = (time.monotonic(), *now)
        total = now[1] - before[2]
        if total <= 0:
            return None
        return round(min(max((now[0] - before[1]) * 100 / total, 0.0), 100.0), 1)

    async def read(self) -> dict:
        return {
            "cpu_percent": await self._cpu_percent(),
            "cpu_count": os.cpu_count(),
            "memory": memory(self._read("meminfo")),
            "disk": disk(self._data_dir),
        }

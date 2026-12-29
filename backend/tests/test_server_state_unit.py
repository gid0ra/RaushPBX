"""Processor, memory and disk of the server (rpbx.server_state)."""

import asyncio
import shutil
import time
from types import SimpleNamespace

import pytest

from rpbx import server_state as ss


def test_cpu_times():
    # user nice system idle iowait irq softirq steal guest guest_nice
    assert ss.cpu_times("cpu  10 1 5 80 4 0 1 2 7 0\ncpu0 1 1 1 1\n") == (19, 103)
    assert ss.cpu_times("") is None
    assert ss.cpu_times("cpu a b c d e f") is None


def test_memory():
    text = "MemTotal:       1000 kB\nMemFree: 100 kB\nMemAvailable:    600 kB\n"
    assert ss.memory(text) == {"total": 1_024_000, "used": 409_600}
    assert ss.memory("MemTotal: 1000 kB\n") is None
    assert ss.memory("") is None


@pytest.mark.parametrize(
    ("used", "level"),
    [(10, "ok"), (80, "ok"), (80.1, "warning"), (90, "warning"), (90.1, "critical")],
)
def test_disk_level(monkeypatch, used, level):
    # 5 % is kept for root: neither used nor free, as in df.
    usage = SimpleNamespace(total=10_500, used=int(used * 100), free=10_000 - int(used * 100))
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage)
    disk = ss.disk("/data")
    assert (disk["percent"], disk["level"]) == (used, level)


def test_disk_not_known():
    assert ss.disk("") is None
    assert ss.disk("/no/such/directory") is None


def test_cpu_between_two_readings(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "_FIRST_WAIT", 0.05)
    stat = tmp_path / "stat"
    stat.write_text("cpu 100 0 0 900 0 0 0 0\n")
    monitor = ss.ServerMonitor("", proc=tmp_path)

    async def first():
        reading = asyncio.create_task(monitor.read())
        await asyncio.sleep(0.01)
        stat.write_text("cpu 125 0 0 975 0 0 0 0\n")
        return await reading

    assert asyncio.run(first())["cpu_percent"] == 25.0
    # The next reading is compared with the last one, without a wait.
    at = time.monotonic()
    monkeypatch.setattr(ss.time, "monotonic", lambda: at + 5)
    stat.write_text("cpu 175 0 0 1025 0 0 0 0\n")
    assert asyncio.run(monitor.read())["cpu_percent"] == 50.0

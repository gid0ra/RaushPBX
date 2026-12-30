"""Heavy questions about calls: few at once, the rest waits without a database connection."""

import asyncio
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import DBAPIError

from rpbx import report_slots
from rpbx.errors import AppError
from rpbx.report_slots import PER_USER, SHORT_DAYS, WAITING, ReportSlots, is_long

NOW = datetime(2026, 12, 30, tzinfo=UTC)


class Db:
    connected = True  # the login was just read

    async def commit(self):
        self.connected = False

    async def execute(self, _statement):
        self.connected = True


class Browser:
    def __init__(self, gone=False):
        self.gone = gone

    async def is_disconnected(self):
        return self.gone


def test_what_is_a_long_question():
    assert is_long(None, None) and is_long(None, NOW)
    assert is_long(NOW - timedelta(days=SHORT_DAYS + 1), NOW)
    assert not is_long(NOW - timedelta(days=SHORT_DAYS), NOW)
    assert is_long(datetime(2000, 1, 1, tzinfo=UTC), None)


def test_small_servers_do_one_thing_at_a_time():
    sizes = {n: ReportSlots(n) for n in (1, 4, 8, 64)}
    assert {n: (s.long._value, s.short._value, s.helpers) for n, s in sizes.items()} == {
        1: (1, 1, 0),
        4: (1, 1, 0),
        8: (1, 2, 1),
        64: (2, 3, 1),
    }


def test_the_others_wait_without_a_connection():
    async def run():
        slots, go, order, dbs = ReportSlots(4), asyncio.Event(), [], [Db() for _ in range(4)]

        async def one(i, long=True):
            async with slots.use(Browser(), dbs[i], i, long):
                order.append(i)
                await go.wait()

        tasks = [asyncio.create_task(one(i)) for i in range(3)]
        await asyncio.sleep(0.01)
        assert order == [0] and slots.waiting == 2
        assert [db.connected for db in dbs[:3]] == [True, False, False]
        # A short question does not wait for the long ones.
        tasks.append(asyncio.create_task(one(3, long=False)))
        await asyncio.sleep(0.01)
        assert order == [0, 3]
        go.set()
        await asyncio.gather(*tasks)
        assert order == [0, 3, 1, 2] and not slots.waiting and not slots.users
        assert slots.long._value == 1 and slots.short._value == 1

    asyncio.run(run())


def test_the_line_has_an_end_for_one_user_and_for_all():
    async def run():
        slots, go = ReportSlots(4), asyncio.Event()

        async def one(user):
            async with slots.use(Browser(), Db(), user, True):
                await go.wait()

        async def refused(user):
            with pytest.raises(AppError) as error:
                await one(user)
            assert (error.value.status_code, error.value.code) == (503, "report.busy")

        tasks = [asyncio.create_task(one(1)) for _ in range(PER_USER)]
        await asyncio.sleep(0.01)
        await refused(1)
        tasks += [asyncio.create_task(one(100 + i)) for i in range(WAITING - PER_USER + 1)]
        await asyncio.sleep(0.01)
        assert slots.waiting == WAITING
        await refused(2)
        # Somebody who gives up makes room.
        tasks[-1].cancel()
        with suppress(asyncio.CancelledError):
            await tasks.pop()
        assert slots.waiting == WAITING - 1
        go.set()
        await asyncio.gather(*tasks)
        await one(1)

    asyncio.run(run())


def test_nothing_is_worked_out_for_a_browser_that_left():
    async def run():
        slots = ReportSlots(4)
        with pytest.raises(AppError):
            async with slots.use(Browser(gone=True), Db(), 1, True):
                raise AssertionError("must not run")
        assert not slots.long.locked() and not slots.users

    asyncio.run(run())


def test_a_question_that_takes_too_long_is_an_error_with_a_name():
    async def run(sqlstate):
        slots = ReportSlots(4)
        try:
            async with slots.use(Browser(), Db(), 1, True):
                raise DBAPIError("select", {}, SimpleNamespace(sqlstate=sqlstate))
        finally:
            assert not slots.long.locked() and not slots.users

    with pytest.raises(AppError) as error:
        asyncio.run(run("57014"))
    assert error.value.code == "report.too_slow"
    with pytest.raises(DBAPIError):
        asyncio.run(run("08006"))


def test_all_questions_of_a_request_have_one_time_limit(monkeypatch):
    monkeypatch.setattr(report_slots, "TIMEOUT_SECONDS", 0.05)

    async def run():
        slots = ReportSlots(4)
        try:
            async with slots.use(Browser(), Db(), 1, True):
                for _ in range(20):  # each one is short
                    await asyncio.sleep(0.01)
        finally:
            assert not slots.long.locked() and not slots.users

    with pytest.raises(AppError) as error:
        asyncio.run(run())
    assert error.value.code == "report.too_slow"


def test_the_slot_is_kept_until_the_thread_has_ended(monkeypatch):
    monkeypatch.setattr(report_slots, "TIMEOUT_SECONDS", 0.02)
    ended = []

    def work():
        time.sleep(0.2)
        ended.append(True)

    async def run():
        slots = ReportSlots(4)
        try:
            async with slots.use(Browser(), Db(), 1, True):
                await report_slots.in_thread(work)
        finally:
            assert ended and not slots.long.locked()

    with pytest.raises(AppError) as error:
        asyncio.run(run())
    assert error.value.code == "report.too_slow"
    assert asyncio.run(report_slots.in_thread(lambda x: x + 1, 1)) == 2

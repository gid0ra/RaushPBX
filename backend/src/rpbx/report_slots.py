"""How many heavy questions about calls the database works on at the same time.

A report of a year with 500,000 calls keeps a processor busy for seconds. The PBX runs on the same
server, so a few long questions run at once, the others wait for their turn, and nobody can fill
the waiting line. While a request waits it holds no database connection: other pages, and the
phones' settings files, go on as usual.
"""

import asyncio
import os
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from rpbx.auth.deps import current_user
from rpbx.deps import get_session
from rpbx.errors import AppError
from rpbx.models import User

SHORT_DAYS = 93  # a longer period, or one without an end, is a long question
WAITING = 20  # requests in line, of everybody
PER_USER = 6  # requests of one user, waiting or running: a page asks for up to four
TIMEOUT_SECONDS = 120  # for one request in its slot, all questions and its file together
_CANCELED = "57014"  # SQLSTATE query_canceled


async def in_thread[**P, T](work: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Runs ``work`` in a thread. A thread cannot be stopped: when the time is over or the request
    is cancelled, this still waits for its end, so that the slot is not given away before."""
    task = asyncio.ensure_future(run_in_threadpool(work, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            with suppress(asyncio.CancelledError):
                await asyncio.wait({task})
        if not task.cancelled():
            task.exception()  # nobody else asks for it
        raise


def _busy() -> AppError:
    return AppError(503, "report.busy", "Too many reports at the same time", {"Retry-After": "10"})


def _too_slow() -> AppError:
    return AppError(503, "report.too_slow", "The report took too long")


class ReportSlots:
    """Counts in this process: rpbx-api runs as one process."""

    def __init__(self, processors: int | None = None) -> None:
        processors = processors or os.cpu_count() or 1
        self.long = asyncio.Semaphore(2 if processors >= 16 else 1)
        self.short = asyncio.Semaphore(max(1, min(3, processors // 4)))
        # A second process of the database for one question only where processors are left.
        self.helpers = 1 if processors >= 8 else 0
        self.waiting = 0
        self.users: Counter[int] = Counter()

    @asynccontextmanager
    async def use(
        self, request: Request, db: AsyncSession, user_id: int, long: bool
    ) -> AsyncIterator[None]:
        gate = self.long if long else self.short
        if self.users[user_id] >= PER_USER or (gate.locked() and self.waiting >= WAITING):
            raise _busy()
        self.users[user_id] += 1
        try:
            await db.commit()  # gives the connection back; nothing was changed
            self.waiting += 1
            try:
                await gate.acquire()
            finally:
                self.waiting -= 1
            try:
                if await _gone(request):
                    raise _busy()  # nobody reads this answer
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    await self._prepare(db)
                    yield
            except TimeoutError as exc:
                raise _too_slow() from exc
            except DBAPIError as exc:
                if getattr(exc.orig, "sqlstate", None) != _CANCELED:
                    raise
                raise _too_slow() from exc
            finally:
                gate.release()
        finally:
            self.users[user_id] -= 1
            if not self.users[user_id]:
                del self.users[user_id]

    async def _prepare(self, db: AsyncSession) -> None:
        """For this transaction: sort many calls in memory, do not compile the statement first
        (JIT; it took longer than it saved), plan it for its own period (after five uses on a
        connection PostgreSQL would take one plan for all periods: 20 seconds, not 0.3), and leave
        processors to the rest of the server."""
        values = {
            "work_mem": "128MB",
            "jit": "off",
            "plan_cache_mode": "force_custom_plan",
            "max_parallel_workers_per_gather": str(self.helpers),
            "statement_timeout": f"{TIMEOUT_SECONDS}s",
        }
        await db.execute(select(*(func.set_config(k, v, True) for k, v in values.items())))


async def _gone(request: Request) -> bool:
    """Whether the browser left while the request waited, e.g. for another period."""
    # The first message may still be the (empty) body of the request.
    return await request.is_disconnected() or await request.is_disconnected()


def is_long(start: datetime | None, end: datetime | None) -> bool:
    return start is None or (end or datetime.now(start.tzinfo)) - start > timedelta(days=SHORT_DAYS)


Slot = Callable[[datetime | None, datetime | None], AbstractAsyncContextManager[None]]


async def _slot(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
) -> Slot:
    """``async with slot(start, end):`` around the questions about the calls of a period, and
    around writing the file with the answers: that is work for a processor too."""
    slots: ReportSlots = request.app.state.report_slots
    return lambda start, end: slots.use(request, db, user.id, is_long(start, end))


UseSlot = Annotated[Slot, Depends(_slot)]

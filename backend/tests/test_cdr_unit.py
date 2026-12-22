"""Call records: writer role password checks and the cdr_pgsql refresh at API start."""

import asyncio

import pytest

from rpbx import cdr
from rpbx.asterisk.ari import AriError


def test_ensure_writer_without_password_does_nothing():
    # No database is reachable at this URL: returning without error means it was not used.
    cdr.ensure_writer("postgresql+asyncpg://rpbx@127.0.0.1:1/none", "")


@pytest.mark.parametrize(
    "password", ["short", "has'quote-and-more-chars", "x" * 129, "abc def 1234567890"]
)
def test_ensure_writer_refuses_unsafe_passwords(password):
    with pytest.raises(ValueError):
        cdr.ensure_writer("postgresql+asyncpg://rpbx@127.0.0.1:1/none", password)


class FakeAri:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls: list[str] = []

    async def restart_module(self, module: str) -> None:
        self.calls.append(module)
        if len(self.calls) <= self.failures:
            raise AriError("Asterisk not reachable")


def test_refresh_retries_until_asterisk_answers():
    ari = FakeAri(failures=2)
    assert asyncio.run(cdr.refresh_asterisk_writer(ari, attempts=5, delay=0)) is True
    assert ari.calls == ["cdr_pgsql.so"] * 3


def test_refresh_gives_up():
    ari = FakeAri(failures=10)
    assert asyncio.run(cdr.refresh_asterisk_writer(ari, attempts=3, delay=0)) is False
    assert len(ari.calls) == 3

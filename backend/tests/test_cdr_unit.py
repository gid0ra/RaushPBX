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


def test_scram_verifier():
    # Format: SCRAM-SHA-256$<iterations>:<salt>$<StoredKey>:<ServerKey> (base64). That
    # PostgreSQL accepts it is checked by the Asterisk smoke test (rpbx_cdr logs in with it).
    verifier = cdr.scram_verifier("pencil", salt=b"0123456789abcdef")
    method, rest = verifier.split("$", 1)
    params, keys = rest.split("$")
    iterations, salt = params.split(":")
    stored, server = keys.split(":")
    assert method == "SCRAM-SHA-256" and iterations == "4096"
    assert salt == "MDEyMzQ1Njc4OWFiY2RlZg=="
    assert len(stored) == len(server) == 44
    assert "pencil" not in verifier
    assert cdr.scram_verifier("pencil") != cdr.scram_verifier("pencil")  # random salt


def test_writer_statement_is_sent_unchanged(monkeypatch):
    sent: list[str] = []

    class Conn:
        async def exec_driver_sql(self, statement):
            sent.append(statement)

    class Begin:
        async def __aenter__(self):
            return Conn()

        async def __aexit__(self, *exc):
            return False

    class Engine:
        def begin(self):
            return Begin()

        async def dispose(self):
            pass

    monkeypatch.setattr(cdr, "make_engine", lambda url: Engine())
    cdr.ensure_writer("postgresql+asyncpg://unused", "abcdefghij0123456789")
    (statement,) = sent
    assert statement.startswith("ALTER ROLE rpbx_cdr WITH LOGIN PASSWORD 'SCRAM-SHA-256$4096:")
    assert "abcdefghij0123456789" not in statement


def test_writer_errors_hide_the_statement(monkeypatch):
    from sqlalchemy.exc import ProgrammingError

    class Conn:
        async def exec_driver_sql(self, statement):
            raise ProgrammingError(statement, None, Exception("boom"))

    class Begin:
        async def __aenter__(self):
            return Conn()

        async def __aexit__(self, *exc):
            return False

    class Engine:
        def begin(self):
            return Begin()

        async def dispose(self):
            pass

    monkeypatch.setattr(cdr, "make_engine", lambda url: Engine())
    with pytest.raises(RuntimeError) as info:
        cdr.ensure_writer("postgresql+asyncpg://unused", "abcdefghij0123456789")
    assert "SCRAM" not in str(info.value) and info.value.__cause__ is None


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

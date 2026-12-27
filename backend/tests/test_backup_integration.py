"""Backup on one device, restore on another one with other keys."""

import asyncio
import io
import json
import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pyrage import passphrase as other_age
from sqlalchemy import make_url

from rpbx import age, backup, cli
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.db.migrate import downgrade, upgrade
from rpbx.errors import AppError
from rpbx.main import create_app
from tests.conftest import TEST_DATABASE_URL, TEST_REDIS_URL
from tests.test_auth_integration import PW, _clean, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

PASS = "a long pass phrase"
OTHER_DB = "rpbx_other_device"


def device(folder: Path, url: str, key: str) -> Settings:
    names = ("sounds", "voicemail", "tftp", "tls", "backups")
    for name in names:
        (folder / name).mkdir(parents=True)
    return Settings(
        environment="test",
        database_url=url,
        redis_url=TEST_REDIS_URL,
        secret_key=key,
        sounds_dir=str(folder / "sounds"),
        voicemail_dir=str(folder / "voicemail"),
        tftp_dir=str(folder / "tftp"),
        tls_dir=str(folder / "tls"),
        backup_dir=str(folder / "backups"),
    )


def sql(settings, statement, *args, database=None):
    async def run():
        db = await backup._connect(settings, database)
        try:
            return [tuple(r) for r in await db.fetch(statement, *args)]
        finally:
            await db.close()

    return asyncio.run(run())


@pytest.fixture
def first(tmp_path):
    """A device in use."""
    s = device(tmp_path / "first", TEST_DATABASE_URL, "first-key-" + "a" * 32)
    box = SecretBox(s.secret_key)
    sql(s, "TRUNCATE extensions, trunks, app_settings RESTART IDENTITY CASCADE")
    sql(s, "INSERT INTO extensions (number, display_name, secret_enc, voicemail_pin_enc)"
        " VALUES ('1001', 'Nora نورا', $1, $2), ('1002', E'tab\\t\\\\N', $1, NULL)",
        box.encrypt("sip-secret"), box.encrypt("4711"))  # fmt: skip
    sql(s, "DELETE FROM extensions WHERE number = '1002'")  # its id must not come back
    sql(s, "INSERT INTO app_settings (key, value) VALUES ('calls.timezone', '\"Asia/Tehran\"')")
    message = Path(s.voicemail_dir, "rpbx/1001/INBOX/msg0000.wav")
    message.parent.mkdir(parents=True)
    message.write_bytes(b"voice" * 50_000)
    Path(s.sounds_dir, "sound-1.wav").write_bytes(b"sound")
    Path(s.sounds_dir, "link").symlink_to("/etc/passwd")
    Path(s.tftp_dir, "fw.sbn").write_bytes(b"firmware")
    for name in ("ca", "server"):
        Path(s.tls_dir, name).mkdir()
    Path(s.tls_dir, "ca/ca.key").write_text("ca key")
    Path(s.tls_dir, "ca/ca.key").chmod(0o600)
    Path(s.tls_dir, "server/panel.pem").write_text("first")
    yield s
    sql(s, "TRUNCATE extensions, app_settings RESTART IDENTITY CASCADE")


@pytest.fixture
def second(tmp_path, first):
    """Another device with its own content."""
    url = make_url(TEST_DATABASE_URL).set(database=OTHER_DB).render_as_string(hide_password=False)
    sql(first, f"DROP DATABASE IF EXISTS {OTHER_DB} WITH (FORCE)")
    sql(first, f"CREATE DATABASE {OTHER_DB}")
    upgrade(url)
    s = device(tmp_path / "second", url, "second-key-" + "b" * 32)
    sql(s, "INSERT INTO extensions (number, display_name, secret_enc) VALUES ('1500', 'x', $1)",
        SecretBox(s.secret_key).encrypt("other"))  # fmt: skip
    Path(s.sounds_dir, "sound-9.wav").write_bytes(b"old")
    Path(s.tls_dir, "server").mkdir()
    Path(s.tls_dir, "server/panel.pem").write_text("second")
    yield s
    sql(first, f"DROP DATABASE IF EXISTS {OTHER_DB} WITH (FORCE)")


def tree(settings):
    root = Path(settings.sounds_dir).parent
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink() and "backups" not in p.parts
    }


def content(settings):
    names = {r[0] for r in sql(settings, "SELECT datname FROM pg_database", database="postgres")}
    base = make_url(settings.database_url).database
    assert not names & {f"{base}_restore", f"{base}_previous"}
    return tree(settings), sql(settings, "SELECT number, secret_enc FROM extensions")


def restore(settings, file, passphrase=PASS):
    return asyncio.run(backup.restore(settings, file, passphrase, "test"))


def test_restore_on_another_device(first, second):
    file = asyncio.run(backup.create(first, PASS))
    assert backup.NAME.fullmatch(file.name) and file.stat().st_mode & 0o777 == 0o600
    data = file.read_bytes()
    # Anybody with the pass phrase can open it without RaushPBX.
    with tarfile.open(fileobj=io.BytesIO(other_age.decrypt(data, PASS)), mode="r:gz") as tar:
        names = tar.getnames()
    assert names[0] == "manifest.json" and "sounds/link" not in names
    assert "tls/server/panel.pem" not in names

    manifest = restore(second, file)
    assert manifest["tables"]["extensions"]
    files, extensions = content(second)
    assert [n for n, _ in extensions] == ["1001"]
    box = SecretBox(second.secret_key)
    assert box.decrypt(extensions[0][1]) == "sip-secret"
    pin = sql(second, "SELECT voicemail_pin_enc, display_name FROM extensions")[0]
    assert box.decrypt(pin[0]) == "4711" and pin[1] == "Nora نورا"
    assert files.pop("tls/server/panel.pem") == b"second"
    expected = tree(first)
    del expected["tls/server/panel.pem"]
    assert files == expected
    assert Path(second.tls_dir, "ca/ca.key").stat().st_mode & 0o777 == 0o600
    assert not list(Path(second.backup_dir).glob(".work*"))
    # New rows get new ids; the numbers of deleted ones are not used again.
    new = sql(second, "INSERT INTO extensions (number, display_name, secret_enc)"
              " VALUES ('1003', 'n', 'x') RETURNING id")  # fmt: skip
    assert new == [(3,)]
    assert sql(second, "SELECT actor FROM audit_log WHERE action = 'backup.restored'")
    with TestClient(create_app(second), client=("127.0.0.1", 5000)) as client:
        assert login(client, "admin", PW).status_code == 200
        assert client.get("/api/settings/calls").json()["timezone"] == "Asia/Tehran"


def test_refused_files_change_nothing(first, second, tmp_path):
    good = asyncio.run(backup.create(first, PASS)).read_bytes()
    before = content(second)

    def variant(change):
        """The same backup with another content."""
        plain, out = io.BytesIO(other_age.decrypt(good, PASS)), io.BytesIO()
        with (
            tarfile.open(fileobj=plain, mode="r:gz") as source,
            age.Writer(out, PASS, 10) as w,
            tarfile.open(fileobj=w, mode="w|gz") as tar,
        ):
            for info in source:
                data = source.extractfile(info).read()
                name, data = change(info.name, data)
                if name:
                    info.name, info.size = name, len(data)
                    tar.addfile(info, io.BytesIO(data))
        return out.getvalue()

    def manifest(**changes):
        return lambda n, d: (
            (n, json.dumps(json.loads(d) | changes).encode()) if n == "manifest.json" else (n, d)
        )

    def renamed(old, new):
        return lambda n, d: (new if n == old else n, d)

    cases = [
        (good, "wrong pass phrase", "wrong_passphrase"),
        (good[:-1], PASS, "damaged"),
        (good[: len(good) // 2], PASS, "damaged"),
        (good[:-40] + bytes([good[-40] ^ 1]) + good[-39:], PASS, "damaged"),
        (b"not a backup", PASS, "damaged"),
        (variant(manifest(revision="9999")), PASS, "newer"),
        (variant(manifest(format=2)), PASS, "newer"),
        (variant(renamed("sounds/sound-1.wav", "sounds/../../x")), PASS, "damaged"),
        (variant(renamed("sounds/sound-1.wav", "/x")), PASS, "damaged"),
        (variant(renamed("tls/ca/ca.key", "tls/server/x")), PASS, "damaged"),
        (variant(renamed("db/extensions", None)), PASS, "damaged"),
        (variant(lambda n, d: (n, b"1\tbad\n" if n == "db/extensions" else d)), PASS, "damaged"),
        (variant(lambda n, d: (n, b"z" * 40 if n == "secret-key" else d)), PASS, "damaged"),
    ]
    file = tmp_path / "file"
    for i, (data, passphrase, code) in enumerate(cases):
        file.write_bytes(data)
        with pytest.raises(AppError) as error:
            restore(second, file, passphrase)
        assert error.value.code == f"backup.{code}", (i, error.value)
        assert content(second) == before, i


@pytest.mark.parametrize("step", ["_fill", "_switch_files", "_switch_database"])
def test_failure_in_any_step_brings_everything_back(first, second, monkeypatch, step):
    file = asyncio.run(backup.create(first, PASS))
    before = content(second)
    real, calls = getattr(backup, step), []

    def fails(*args):
        calls.append(1)
        if step == "_switch_files" and len(calls) < 3:
            return real(*args)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backup, step, fails)
    with pytest.raises(AppError) as error:
        restore(second, file)
    assert error.value.code == "backup.no_space"
    assert content(second) == before


@pytest.mark.parametrize("moment", ["before", "after"])
def test_power_cut_around_the_switch(first, second, monkeypatch, moment):
    """The next start finishes or undoes the files, as the database in use says."""
    file = asyncio.run(backup.create(first, PASS))
    before = content(second)
    real_switch, real_recover, real_drop = (
        backup._switch_database, backup.recover, backup._drop
    )  # fmt: skip

    class PowerCut(BaseException):
        pass

    async def cut(*args):
        if moment == "after":
            await real_switch(*args)
        raise PowerCut

    async def nothing(*_args):
        pass

    monkeypatch.setattr(backup, "_switch_database", cut)
    monkeypatch.setattr(backup, "recover", nothing)
    monkeypatch.setattr(backup, "_drop", nothing)
    with pytest.raises(PowerCut):
        restore(second, file)
    asyncio.run(real_recover(second))
    for name in ("restore", "previous"):
        asyncio.run(real_drop(second, f"{OTHER_DB}_{name}"))
    if moment == "before":
        assert content(second) == before
    else:
        files, extensions = content(second)
        assert [n for n, _ in extensions] == ["1001"] and files["sounds/sound-1.wav"] == b"sound"


def test_older_schema_is_migrated(first, second):
    downgrade(first.database_url, "0015")
    try:
        file = asyncio.run(backup.create(first, PASS))
    finally:
        upgrade(first.database_url)
    assert restore(second, file)["revision"] == "0015"
    assert sql(second, "SELECT version_num FROM alembic_version") != [("0015",)]
    assert sql(second, "SELECT number FROM extensions") == [("1001",)]


def test_every_secret_column_is_known():
    assert set(backup._secret_columns()) >= {
        ("extensions", "secret_enc"),
        ("extensions", "voicemail_pin_enc"),
        ("phones", "prov_token_enc"),
        ("trunks", "secret_enc"),
    }


def test_command_line(first, second, monkeypatch):
    def run(settings, *argv, typed=PASS):
        monkeypatch.setattr("sys.stdin", io.StringIO(typed + "\n"))
        return asyncio.run(cli.run(cli.build_parser().parse_args(argv), settings))

    with pytest.raises(AppError, match="12 characters"):
        run(first, "backup", "--passphrase-stdin", typed="short")
    path = Path(run(first, "backup", "--passphrase-stdin"))
    assert "restored" in run(second, "restore", str(path), "--yes", "--passphrase-stdin")
    with pytest.raises(cli.CliError, match="no such file"):
        run(second, "restore", "nothing", "--yes", "--passphrase-stdin")

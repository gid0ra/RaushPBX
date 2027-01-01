"""Backup on one device, restore on another one with other keys."""

import asyncio
import io
import json
import os
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from pyrage import passphrase as other_age
from sqlalchemy import make_url

from rpbx import age, backup, backup_jobs, cli
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.db import make_engine, make_sessionmaker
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


def with_recording(settings, name, data):
    """The device with a folder for recordings, as the API makes it, and one recording."""
    store = Path(settings.sounds_dir).parent / "recordings/calls/store"
    call = store / "202701" / name
    call.mkdir(parents=True)
    (store / ".in").mkdir()
    (store / ".in/raw.sln16").write_bytes(b"not finished")
    store.chmod(0o700)
    (call / "mix.ogg").write_bytes(data)
    return settings.model_copy(update={"recordings_dir": str(store.parents[1])}), store


def found(store):
    return {p.relative_to(store).as_posix(): p.read_bytes() for p in store.rglob("*.ogg")}


def test_recordings_only_when_asked(first, second):
    first, _ = with_recording(first, "a-1767261600000", b"from the backup")
    second, store = with_recording(second, "b-1767261600001", b"made here")
    without = asyncio.run(backup.create(first, PASS))
    assert b"from the backup" not in other_age.decrypt(without.read_bytes(), PASS)
    with tarfile.open(
        fileobj=io.BytesIO(other_age.decrypt(without.read_bytes(), PASS)), mode="r:gz"
    ) as tar:
        assert not any(n.startswith("recordings") for n in tar.getnames())
    # Recordings that are not in the backup must not be lost with a restore.
    restore(second, without)
    assert found(store) == {"202701/b-1767261600001/mix.ogg": b"made here"}

    sql(first, "INSERT INTO app_settings (key, value) VALUES ('backup.settings', $1)",
        json.dumps({"recordings": True}))  # fmt: skip
    restore(second, asyncio.run(backup.create(first, PASS)))
    assert found(store) == {"202701/a-1767261600000/mix.ogg": b"from the backup"}
    assert (store / "202701").stat().st_mode & 0o777 == 0o700
    assert (store / ".in/raw.sln16").exists() and not (store / ".restore").exists()


def test_the_backup_before_a_restore_has_what_is_replaced(first, second, monkeypatch):
    first, _ = with_recording(first, "a-1767261600000", b"from the backup")
    second, store = with_recording(second, "b-1767261600001", b"made here")
    sql(second, "DELETE FROM app_settings WHERE key = 'backup.settings'")  # recordings: off
    sql(second, "INSERT INTO users (username, password_hash, role) VALUES ('own', 'x', 'admin')")
    file = asyncio.run(backup.create(first, PASS, recordings=True))
    monkeypatch.setattr(backup_jobs, "restart", lambda: None)

    async def run():
        engine = make_engine(second.database_url)
        jobs = backup_jobs.BackupJobs(
            second, make_sessionmaker(engine), SecretBox(second.secret_key)
        )
        await jobs._restore(file, PASS, PASS, "test")
        await engine.dispose()

    asyncio.run(run())
    assert list(found(store).values()) == [b"from the backup"]
    [safety] = backup.files(second)
    assert backup.holds_recordings(safety, PASS)
    restore(second, safety)
    assert found(store) == {"202701/b-1767261600001/mix.ogg": b"made here"}


def test_a_linked_folder_for_recordings_is_not_used(first, tmp_path):
    first, store = with_recording(first, "a-1767261600000", b"mine")
    store.rename(tmp_path / "elsewhere")
    store.symlink_to(tmp_path / "elsewhere")
    assert backup.RECORDINGS not in backup.areas(first)
    with pytest.raises(AppError, match="not usable"):
        asyncio.run(backup.create(first, PASS, recordings=True))
    assert backup.files(first) == []
    asyncio.run(backup.create(first, PASS))


@pytest.mark.parametrize("wanted", [True, False])
def test_failed_restore_keeps_the_recordings(first, second, monkeypatch, wanted):
    first, _ = with_recording(first, "a-1767261600000", b"from the backup")
    second, store = with_recording(second, "b-1767261600001", b"made here")
    sql(first, "INSERT INTO app_settings (key, value) VALUES ('backup.settings', $1)",
        json.dumps({"recordings": wanted}))  # fmt: skip
    file = asyncio.run(backup.create(first, PASS))

    async def broken(*_args):
        raise OSError("no")

    monkeypatch.setattr(backup, "_switch_database", broken)
    with pytest.raises(AppError):
        restore(second, file)
    assert found(store) == {"202701/b-1767261600001/mix.ogg": b"made here"}


def test_phone_web_passwords_move_with_a_restore(first, second):
    box = SecretBox(first.secret_key)
    now = datetime.now(UTC)
    sql(first, "TRUNCATE phones CASCADE")
    sql(first, "INSERT INTO phones (mac, vendor, web_password_enc, web_password_set_at,"
        " web_password_fetched) VALUES ('c074ad000001', 'grandstream', $1, $2, $2)",
        box.encrypt("Phone-pass-1"), now)  # fmt: skip
    sql(first, "INSERT INTO phone_accounts (phone_id, position, extension)"
        " SELECT id, 2, '1009' FROM phones")  # fmt: skip
    value = {"password_enc": box.encrypt("Default-pass-1"), "set_at": now.isoformat()}
    sql(first, "INSERT INTO app_settings (key, value) VALUES ('phones.web_password', $1)",
        json.dumps(value))  # fmt: skip
    try:
        restore(second, asyncio.run(backup.create(first, PASS)))
        with TestClient(create_app(second), client=("127.0.0.1", 5000)) as client:
            assert login(client, "admin", PW).status_code == 200
            phone = client.get("/api/phones").json()[0]
            assert phone["accounts"] == [None, "1009"]
            phone = phone["web_password"]
            assert phone["source"] == "phone" and phone["fetched"]
            answer = client.get("/api/phones/c074ad000001/web-password").json()
            assert answer["password"] == "Phone-pass-1"
            answer = client.get("/api/settings/phones/web-password").json()
            assert answer["password"] == "Default-pass-1"
    finally:
        for device_settings in (first, second):
            sql(device_settings, "TRUNCATE phones CASCADE")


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
        (variant(renamed("db/extensions/000000", None)), PASS, "damaged"),
        (
            variant(lambda n, d: (n, b"1\tbad\n" if n == "db/extensions/000000" else d)),
            PASS,
            "damaged",
        ),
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
    real_switch, real_settle = backup._switch_database, backup._settle

    class PowerCut(BaseException):
        pass

    async def cut(*args):
        if moment == "after":
            await real_switch(*args)
        raise PowerCut

    async def nothing(*_args):
        pass

    async def settle_once(*args):
        monkeypatch.setattr(backup, "_settle", nothing)
        await real_settle(*args)

    monkeypatch.setattr(backup, "_switch_database", cut)
    monkeypatch.setattr(backup, "_settle", settle_once)
    monkeypatch.setattr(backup, "_drop", nothing)
    with pytest.raises(PowerCut):
        restore(second, file)
    monkeypatch.undo()
    asyncio.run(backup.recover(second))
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


@pytest.fixture
def nora(first):
    """Somebody with a role that an admin made, on the first device."""

    def clean():
        sql(first, "DELETE FROM users WHERE username = 'nora'")
        sql(first, "DELETE FROM roles WHERE key = 'r1'")

    clean()
    sql(first, OWN_ROLE)
    sql(first, "INSERT INTO users (username, password_hash, role) VALUES ('nora', 'x', 'r1')")
    yield
    clean()


OWN_ROLE = "INSERT INTO roles (key, name, permissions) VALUES ('r1', 'Desk', '[\"hours.view\"]')"
ROLES = "SELECT u.role, r.permissions::text FROM users u JOIN roles r ON r.key = u.role"


def test_own_roles_move_with_a_restore(first, second, nora):
    restore(second, asyncio.run(backup.create(first, PASS)))
    assert sql(second, f"{ROLES} WHERE username = 'nora'") == [("r1", '["hours.view"]')]


def test_a_backup_from_before_the_roles(first, second, nora):
    """Its users stay what they were; the roles of this device go with all that is replaced."""
    downgrade(first.database_url, "0033")
    try:
        file = asyncio.run(backup.create(first, PASS))
    finally:
        upgrade(first.database_url)
    sql(second, OWN_ROLE)
    assert restore(second, file)["revision"] == "0033"
    assert sql(second, "SELECT key FROM roles ORDER BY key") == [("admin",), ("operator",)]
    assert sql(second, f"{ROLES} WHERE username = 'nora'") == [("operator", "[]")]


def test_every_secret_column_is_known():
    assert set(backup._secret_columns()) >= {
        ("extensions", "secret_enc"),
        ("extensions", "voicemail_pin_enc"),
        ("phones", "prov_token_enc"),
        ("phones", "web_password_enc"),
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


def test_large_tables_go_in_pieces(first, second, monkeypatch):
    monkeypatch.setattr(backup, "PIECE", 10)
    file = asyncio.run(backup.create(first, PASS))
    with tarfile.open(
        fileobj=io.BytesIO(other_age.decrypt(file.read_bytes(), PASS)), mode="r:gz"
    ) as tar:
        assert sum(n.startswith("db/users/") for n in tar.getnames()) > 1
    restore(second, file)
    assert content(second)[1][0][0] == "1001"


def test_full_disk_stops_the_backup(first, monkeypatch):
    monkeypatch.setattr(backup, "PIECE", 10)
    monkeypatch.setattr(backup, "RESERVE", 1 << 60)
    with pytest.raises(AppError) as error:
        asyncio.run(backup.create(first, PASS))
    assert error.value.code == "backup.no_space"
    assert [p.name for p in Path(first.backup_dir).iterdir()] == [".lock"]


def test_nothing_readable_is_on_the_disk_while_a_backup_runs(first, monkeypatch):
    seen = []
    real = backup._add_files

    def look(*args):
        seen.extend(p.name for p in Path(first.backup_dir).iterdir())
        real(*args)

    monkeypatch.setattr(backup, "_add_files", look)
    asyncio.run(backup.create(first, PASS))
    assert all(n == ".lock" or n.endswith(".age.part") for n in seen) and len(seen) == 2


def test_links_from_asterisk_are_not_followed(first):
    """Asterisk can write to the voicemail directory; the CA's key must not end up as a message."""
    box = Path(first.voicemail_dir, "rpbx/1001/INBOX")
    (box / "msg0001.wav").symlink_to(Path(first.tls_dir, "ca/ca.key"))
    (box.parent / "Old").symlink_to(Path(first.tls_dir, "ca"))
    os.mkfifo(box / "msg0002.wav")
    names = [n for n, _, _ in backup._contents(backup.areas(first)["voicemail"])]
    assert names == ["rpbx/1001/INBOX/msg0000.wav"]


def test_a_foreign_work_directory_is_not_used(first, second, monkeypatch, tmp_path):
    """Somebody swaps the restore's directory for a link to another place."""
    file = asyncio.run(backup.create(first, PASS))
    target = tmp_path / "elsewhere"
    (target / "new").mkdir(parents=True)
    real = backup._unpack

    def swapped(*args):
        work = Path(second.voicemail_dir, backup.WORK)
        work.rename(work.with_name(".aside"))
        work.symlink_to(target)
        return real(*args)

    monkeypatch.setattr(backup, "_unpack", swapped)
    restore(second, file)
    assert not list((target / "new").iterdir())
    assert Path(second.voicemail_dir, "rpbx/1001/INBOX/msg0000.wav").exists()
    # A forged one is refused, and the start goes on.
    area = backup.areas(second)["voicemail"]
    Path(second.voicemail_dir, backup.WORK).mkdir(mode=0o777)
    os.chmod(Path(second.voicemail_dir, backup.WORK), 0o777)  # noqa: S103
    with pytest.raises(PermissionError), backup._work(area):
        pass
    asyncio.run(backup.recover(second))


def test_sessions_end_with_a_restore_and_at_the_next_start(first, second):
    def sessions(value=None):
        async def run():
            r = aioredis.from_url(TEST_REDIS_URL)
            try:
                if value:
                    await r.set("session:x", value)
                return await r.dbsize()
            finally:
                await r.aclose()

        return asyncio.run(run())

    file = asyncio.run(backup.create(first, PASS))
    sessions("old user")
    restore(second, file)
    assert sessions() == 0
    sessions("began in the moment of the switch")
    asyncio.run(backup.recover(second))
    assert sessions() == 0
    sessions("a normal one")
    asyncio.run(backup.recover(second))
    assert sessions() == 1


@pytest.mark.parametrize("cut_at", range(1, 9))
def test_a_second_power_cut_during_the_undo_loses_nothing(first, second, monkeypatch, cut_at):
    for name in ("a.wav", "b.wav", "c.wav"):
        Path(second.sounds_dir, name).write_text(name)
    file = asyncio.run(backup.create(first, PASS))
    before = content(second)

    class PowerCut(BaseException):
        pass

    async def cut(*_args):
        raise PowerCut

    async def nothing(*_args):
        pass

    real_settle = backup._settle

    async def settle_once(*args):
        monkeypatch.setattr(backup, "_settle", nothing)
        await real_settle(*args)

    monkeypatch.setattr(backup, "_switch_database", cut)
    monkeypatch.setattr(backup, "_settle", settle_once)
    monkeypatch.setattr(backup, "_drop", nothing)
    with pytest.raises(PowerCut):
        restore(second, file)
    monkeypatch.undo()

    steps = []
    real_remove, real_rename = backup._remove, Path.rename

    def counted(real):
        def call(*args):
            steps.append(1)
            if len(steps) == cut_at:
                raise PowerCut
            return real(*args)

        return call

    monkeypatch.setattr(backup, "_remove", counted(real_remove))
    monkeypatch.setattr(Path, "rename", counted(real_rename))
    with pytest.raises(PowerCut):
        asyncio.run(backup.recover(second))
    monkeypatch.undo()
    asyncio.run(backup.recover(second))
    assert content(second) == before


def test_odd_names_do_not_spoil_a_backup(first, second):
    """What a restore would refuse is not put into a backup."""
    box = Path(first.voicemail_dir, "rpbx/1001/INBOX")
    for name in (".hidden", "back\\slash", os.fsdecode(b"not-utf8-\xff"), "نام.wav"):
        (box / name).write_bytes(b"x")
    restore(second, asyncio.run(backup.create(first, PASS)))
    names = {p.name for p in Path(second.voicemail_dir, "rpbx/1001/INBOX").iterdir()}
    assert names == {"msg0000.wav", "نام.wav"}


def test_a_backup_that_cannot_be_read_back_is_not_kept(first, monkeypatch):
    def broken(*_args):
        raise backup._wrong("test")

    monkeypatch.setattr(backup, "_entries", broken)
    with pytest.raises(AppError) as error:
        asyncio.run(backup.create(first, PASS))
    assert error.value.code == "backup.failed" and not backup.files(first)


def test_failed_clean_up_does_not_undo_a_restore(first, second, monkeypatch):
    file = asyncio.run(backup.create(first, PASS))

    async def down(*_args):
        raise OSError("redis is down")

    monkeypatch.setattr(backup, "_end_sessions", down)
    restore(second, file)
    monkeypatch.undo()
    asyncio.run(backup.recover(second))
    assert content(second)[1][0][0] == "1001"
    assert not list(Path(second.sounds_dir).glob(".restore"))

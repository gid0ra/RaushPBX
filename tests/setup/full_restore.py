"""A backup with the saved pass phrase, restored completely on another device (run.sh).

Runs in the API image with made-up data only. The second device has its own database, directories
and secret key. Everything goes through the real command line; then every table and every file is
compared, with the secrets decrypted by the key of each device.
"""

import asyncio
import json
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

import asyncpg
from sqlalchemy import make_url

from rpbx import backup, backup_jobs, networks
from rpbx.crypto import SecretBox
from rpbx.db.migrate import upgrade

PASSPHRASE = "made up " + secrets.token_hex(12)
AREAS = ("sounds", "voicemail", "tftp", "tls", "backups")
CALLS = 5000
# What a restore writes itself or leaves out on purpose (rpbx.backup).
OWN_SETTINGS = {
    *backup._NOT_RESTORED,
    backup.RESTORED_KEY,
    networks.PHONE_KEY,
    networks.MANAGEMENT_KEY,
}


class Device:
    def __init__(self, name: str) -> None:
        self.root = Path(tempfile.mkdtemp(prefix=f"{name}-"))
        for area in AREAS:
            (self.root / area).mkdir(parents=True)
        self.url = make_url(os.environ["RPBX_DATABASE_URL"]).set(database=f"rpbx_{name}")
        self.key = secrets.token_hex(24)
        self.box = SecretBox(self.key)
        self.env = os.environ | {
            "RPBX_DATABASE_URL": self.url.render_as_string(hide_password=False),
            "RPBX_SECRET_KEY": self.key,
            "RPBX_BACKUP_DIR": str(self.root / "backups"),
            **{f"RPBX_{a.upper()}_DIR": str(self.root / a) for a in AREAS[:4]},
        }

    def connect(self, database: str | None = None):
        u = self.url
        return asyncpg.connect(
            host=u.host, port=u.port, user=u.username, password=u.password,
            database=database or u.database,
        )  # fmt: skip

    def admin(self, *args: str, typed: str = "") -> str:
        done = subprocess.run(
            ["rpbx-admin", *args], env=self.env, input=typed, capture_output=True, text=True
        )
        assert PASSPHRASE not in done.stdout + done.stderr, f"{args[0]} shows the pass phrase"
        assert done.returncode == 0, f"{args[0]}: {done.stderr}"
        return done.stdout.strip()

    def files(self) -> dict[str, bytes]:
        found = {}
        for area in AREAS[:4]:
            for path in (self.root / area).rglob("*"):
                if path.is_file():
                    found[path.relative_to(self.root).as_posix()] = path.read_bytes()
        return found

    def _open(self, value):
        """Secrets are stored with another key on every device: compare what they say."""
        if isinstance(value, dict):
            return {
                k: self.box.decrypt(v) if k.endswith("_enc") and v else self._open(v)
                for k, v in value.items()
            }
        return [self._open(v) for v in value] if isinstance(value, list) else value

    async def tables(self) -> dict[str, list]:
        db = await self.connect()
        try:
            names = await db.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            out = {}
            for (name,) in names:
                rows = await db.fetch(f'SELECT to_jsonb(t) FROM "{name}" t')
                opened = (self._open(json.loads(r[0])) for r in rows)
                out[name] = sorted(json.dumps(r, sort_keys=True) for r in opened)
            return out
        finally:
            await db.close()


async def create(device: Device) -> None:
    db = await device.connect("postgres")
    try:
        await db.execute(f'CREATE DATABASE "{device.url.database}"')
    finally:
        await db.close()


async def fill(device: Device) -> None:
    """Made-up content: users, extensions, a trunk, calls, settings and files."""
    db = await device.connect()
    try:
        await db.executemany(
            "INSERT INTO extensions (number, display_name, secret_enc, voicemail_pin_enc)"
            " VALUES ($1, $2, $3, $4)",
            [
                (str(1000 + i), f"داخلی {i}\t\\N 'x'", device.box.encrypt(secrets.token_hex(8)),
                 device.box.encrypt(f"{i:04}") if i % 2 else None)
                for i in range(1, 51)
            ],
        )  # fmt: skip
        await db.execute(
            'INSERT INTO cdr (start, answer, "end", src, dst, duration, billsec, disposition,'
            " uniqueid, linkedid) SELECT t, t + interval '3 s', t + interval '60 s', '1001',"
            " '09' || n, 60, 57, 'ANSWERED', 'u' || n, 'u' || n FROM"
            " (SELECT n, timestamptz '2026-12-01' + n * interval '1 minute' AS t"
            " FROM generate_series(1, $1::int) n) x",
            CALLS,
        )
        await db.execute(
            "INSERT INTO queue_log (time, callid, queuename, event)"
            " SELECT now(), 'u' || n, 'rpbx-2200', 'ENTERQUEUE' FROM generate_series(1, 500) n"
        )
        await db.execute("INSERT INTO sounds (label) VALUES ('خوش آمدید')")
        await db.execute(
            "INSERT INTO app_settings (key, value) VALUES ('calls.timezone', '\"Asia/Tehran\"'),"
            " ($1, $2)",
            backup_jobs.SETTINGS_KEY,
            json.dumps({"passphrase_enc": device.box.encrypt(PASSPHRASE)}),
        )
    finally:
        await db.close()
    for name, size in {
        "sounds/sound-1.wav": 300_000,
        "voicemail/rpbx/1001/INBOX/msg0000.wav": 800_000,
        "voicemail/rpbx/1001/INBOX/msg0000.txt": 200,
        "tftp/firmware.sbn": 100_000,
        "tls/ca/ca.pem": 1000,
        "tls/ca/ca.key": 1000,
    }.items():
        path = device.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secrets.token_bytes(size))


def settings_only(rows: list[str]) -> list[str]:
    return [r for r in rows if json.loads(r)["key"] not in OWN_SETTINGS]


def main() -> None:
    first, second = Device("first"), Device("second")
    for device in (first, second):
        asyncio.run(create(device))
        upgrade(device.env["RPBX_DATABASE_URL"])
    print(first.admin("create-user", "admin", "--role", "admin").splitlines()[0])
    first.admin(
        "create-trunk", "prov1", "--type", "registration", "--host", "sip.example.net",
        "--username", "2100", "--password-stdin", typed="made-up-trunk-secret\n",
    )  # fmt: skip
    asyncio.run(fill(first))
    second.admin("create-user", "somebody", "--role", "admin")
    (second.root / "sounds/old.wav").write_bytes(b"must go away")

    file = Path(first.admin("backup", "--saved-passphrase"))
    assert PASSPHRASE.encode() not in file.read_bytes()
    want, want_files = asyncio.run(first.tables()), first.files()
    print(second.admin("restore", str(file), "--yes", "--passphrase-stdin", typed=PASSPHRASE))
    got, got_files = asyncio.run(second.tables()), second.files()

    assert got_files == want_files, f"files differ: {sorted(set(got_files) ^ set(want_files))}"
    assert set(got) == set(want), "tables differ"
    for name in want:
        a, b = want[name], got[name]
        if name == "app_settings":
            a, b = settings_only(a), settings_only(b)
        if name == "audit_log":  # the restore itself is written down
            assert len(b) == len(a) + 1 and set(a) < set(b), "audit log differs"
        else:
            assert a == b, f"{name}: {len(a)} rows before, {len(b)} after, or other content"
    assert len(got["cdr"]) == CALLS and len(got["extensions"]) == 50 and len(got["trunks"]) == 1
    print(f"full restore: {len(want)} tables with {sum(map(len, want.values()))} rows and "
          f"{len(want_files)} files are the same")  # fmt: skip


main()

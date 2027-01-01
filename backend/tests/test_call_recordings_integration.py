"""Recordings of calls: taking them in, and the API, with real PostgreSQL, Redis and ffmpeg."""

import asyncio
import io
import math
import os
import shutil
import subprocess
import zipfile
from array import array
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx import call_recordings as rec
from rpbx.asterisk.ami import AmiError
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog, CallRecord, CallRecording

from .conftest import TEST_DATABASE_URL
from .test_call_recordings_unit import B2, A, B, D, T, write
from .test_extensions_integration import _clean, _query, _schema, as_user  # noqa: F401

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg"),
]


class FakeAmi:
    def __init__(self):
        self.live, self.down = [], False

    async def channels(self):
        if self.down:
            raise AmiError("down")
        return [{"Uniqueid": i, "Linkedid": i} for i in self.live]


@pytest.fixture
def folders(tmp_path):
    found = rec.Folders(tmp_path)
    found.prepare()
    return found


@pytest.fixture
def ami():
    return FakeAmi()


@pytest.fixture(autouse=True)
def _empty():
    async def clean():
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            for model in (CallRecording, CallRecord):
                for row in await db.scalars(select(model)):
                    await db.delete(row)
            await db.commit()
        await engine.dispose()

    asyncio.run(clean())


@pytest.fixture
def client(settings):
    # Without the directory the loop does not run by itself; the API gets it after the start.
    with TestClient(create_app(settings)) as c:
        yield c


def work(folders, ami, what="take_in", *args):
    """One step of the recorder, as its loop does it."""

    async def run():
        engine = make_engine(TEST_DATABASE_URL)
        try:
            recorder = rec.Recorder(folders, make_sessionmaker(engine), ami)
            return await getattr(recorder, what)(*args)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def rows():
    return asyncio.run(_query(select(CallRecording).order_by(CallRecording.id)))


def tone(path, hertz):
    step = 2 * math.pi * hertz / rec.RATE
    size = path.stat().st_size // 2
    path.write_bytes(array("h", (round(8000 * math.sin(step * i)) for i in range(size))).tobytes())


def loud(audio: bytes, hertz, at, seconds=0.5):
    """How loud a tone is in an Ogg file (or a WAV), ``at`` seconds after the start."""
    args = ["-loglevel", "error", "-i", "pipe:0", "-ar", "16000", "-ac", "1", "-f", "s16le"]
    pcm = subprocess.run(  # noqa: S603
        [shutil.which("ffmpeg"), *args, "pipe:1"], input=audio, capture_output=True, check=True
    ).stdout
    part = array("h", pcm[: len(pcm) // 2 * 2])[int(at * rec.RATE) :][: int(seconds * rec.RATE)]
    step = 2 * math.pi * hertz / rec.RATE
    cos = sum(x * math.cos(step * i) for i, x in enumerate(part))
    sin = sum(x * math.sin(step * i) for i, x in enumerate(part))
    return 2 * math.hypot(cos, sin) / max(len(part), 1)


def a_call(folders):
    """Two seconds between 1001 (500 Hz) and 1002 (1200 Hz), a gap of one second for somebody
    who is never recorded, and two seconds between 1001 and 1003 (2300 Hz)."""
    for who, own, other, hertz, at in (
        ("1001", A, B, 500, 0), ("1002", B, A, 1200, 0),
        ("1001", A, D, 500, 3000), ("1003", D, A, 2300, 3000),
    ):  # fmt: skip
        tone(write(folders.done, T + at, A, own, other, who, 2), hertz)
    write(folders.done, T + 2000, A, A, B2, "1009", kind="never")


def old_enough(folders):
    for path in folders.done.iterdir():
        os.utime(path, (1, 1))


def record(linkedid=A):
    """The call record of Asterisk."""

    async def add():
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            start = datetime.fromtimestamp(T / 1000, UTC)
            db.add(CallRecord(start=start, answer=start, end=start + timedelta(seconds=5),
                              linkedid=linkedid, uniqueid=linkedid, rpbx_direction="internal",
                              rpbx_from="1001", rpbx_to="1002", disposition="ANSWERED",
                              billsec=5, duration=5))  # fmt: skip
            await db.commit()
        await engine.dispose()

    asyncio.run(add())


def test_from_asterisk_to_the_panel(client, folders, ami):
    a_call(folders)
    old_enough(folders)
    record()
    record("1798811000.7")  # a call without a recording
    # Nothing happens while the call goes on, or while Asterisk does not answer.
    ami.live = [D]
    assert work(folders, ami) == 0
    ami.down = True
    assert work(folders, ami) == 0
    assert rows() == []
    ami.live, ami.down = ["1798811999.1"], False
    assert work(folders, ami) == 1
    assert work(folders, ami) == 0
    (row,) = rows()
    assert (row.state, row.duration_ms, row.sides) == ("ready", 5000, ["1001", "1002", "1003"])
    assert row.parts == [
        {"at": 0, "ms": 2000, "who": ["1001", "1002"]},
        {"at": 2000, "never": "1009"},
        {"at": 3000, "ms": 2000, "who": ["1001", "1003"]},
    ]
    # The files of Asterisk are gone, the new ones are only for the API.
    assert not any(any(f.iterdir()) for f in (folders.done, folders.live, folders.taken))
    assert row.bytes == sum(p.stat().st_size for p in folders.files(row.folder).iterdir())

    client.app.state.settings.recordings_dir = str(folders.calls.parent)
    admin = as_user(client, "admin")
    calls = admin.get("/api/cdr").json()["items"]
    assert [bool(c["recording"]) for c in calls].count(True) == 1
    page = admin.get("/api/cdr", params={"recorded": "true"}).json()
    assert page["total"] == 1
    found = page["items"][0]["recording"]
    assert (found["id"], found["state"], len(found["parts"])) == (row.id, "ready", 3)
    assert "folder" not in found and "sources" not in found

    # 150 pieces of 33 ms: 1001 talks at the beginning and the end, 1003 only at the end.
    first, _, third = admin.get(f"/api/recordings/{row.id}").json()["peaks"]
    assert (len(first), first[30] > 15, first[75], first[110] > 15) == (150, True, 0, True)
    assert (third[30], third[110] > 15) == (0, True)

    audio = admin.get(f"/api/recordings/{row.id}/audio")
    assert audio.headers["content-type"] == "audio/ogg"
    assert audio.headers["cache-control"] == "private, no-store"
    for hertz, at, heard in ((500, 0.5, True), (1200, 0.5, True), (2300, 0.5, False),
                             (500, 2.25, False), (500, 3.5, True), (1200, 3.5, False),
                             (2300, 3.5, True)):  # fmt: skip
        assert (loud(audio.content, hertz, at) > 3000) is heard, (hertz, at)
    piece = admin.get(f"/api/recordings/{row.id}/audio", headers={"Range": "bytes=0-9"})
    assert (piece.status_code, len(piece.content)) == (206, 10)

    mixed = admin.get(f"/api/recordings/{row.id}/download")
    assert mixed.content == audio.content
    assert "attachment" in mixed.headers["content-disposition"]
    packed = admin.get(f"/api/recordings/{row.id}/download", params={"sides": "separate"})
    with zipfile.ZipFile(io.BytesIO(packed.content)) as file:
        names = file.namelist()
        assert [n.rsplit("-", 1)[1] for n in names] == ["1001.ogg", "1002.ogg", "1003.ogg"]
        third = file.read(names[2])
    # Every side has its place on the same time line, and nobody else in it.
    assert loud(third, 2300, 3.5) > 3000
    assert loud(third, 2300, 1) < 100 and loud(third, 500, 3.5) < 100

    assert admin.delete(f"/api/recordings/{row.id}").status_code == 204
    assert rows() == [] and not folders.files(row.folder).exists()
    gone = admin.get(f"/api/recordings/{row.id}/audio")
    assert gone.json()["error"]["code"] == "recording.not_found"
    assert admin.get("/api/cdr").json()["total"] == 2

    log = asyncio.run(
        _query(select(AuditLog).where(AuditLog.action.startswith("recording.")).order_by("id"))
    )
    assert [e.action for e in log] == [
        "recording.listen", "recording.download", "recording.download", "recording.delete",
    ]  # fmt: skip
    assert log[0].details["who"] == ["1001", "1002", "1003"]


def test_only_admins(client, folders, ami):
    a_call(folders)
    old_enough(folders)
    record()
    work(folders, ami)
    client.app.state.settings.recordings_dir = str(folders.calls.parent)
    (row,) = rows()
    paths = (f"/api/recordings/{row.id}", f"/api/recordings/{row.id}/audio", f"/api/recordings/{row.id}/download",
             "/api/recordings/settings", "/api/cdr?recorded=true",
             "/api/cdr/export.csv?recorded=true")  # fmt: skip
    assert client.get(paths[0]).status_code == 401
    operator = as_user(client, "oper")
    for path in paths:
        assert operator.get(path).json()["error"]["code"] == "auth.forbidden", path
    assert operator.delete(f"/api/recordings/{row.id}").status_code == 403
    (call,) = operator.get("/api/cdr").json()["items"]
    assert call["recording"] is None
    assert len(rows()) == 1


def test_repeated_after_a_power_cut(folders, ami):
    """The files of Asterisk are still there although the recording is finished."""
    a_call(folders)
    old_enough(folders)
    kept = {p.name: p.read_bytes() for p in folders.done.iterdir()}
    assert work(folders, ami) == 1
    (row,) = rows()
    for name, content in kept.items():
        (folders.done / name).write_bytes(content)
    old_enough(folders)
    assert work(folders, ami) == 1
    assert [r.id for r in rows()] == [row.id]
    assert not any(folders.taken.iterdir())
    # Or the files were written, but the cut came before the database knew them.
    asyncio.run(_forget())
    for name, content in kept.items():
        (folders.done / name).write_bytes(content)
    old_enough(folders)
    assert work(folders, ami) == 1
    (again,) = rows()
    assert again.folder == row.folder and (folders.files(row.folder) / "mix.ogg").is_file()


async def _forget():
    engine = make_engine(TEST_DATABASE_URL)
    async with make_sessionmaker(engine)() as db:
        for row in await db.scalars(select(CallRecording)):
            await db.delete(row)
        await db.commit()
    await engine.dispose()


def test_cut_off_and_silent(folders, ami):
    cut = write(folders.live, T, A, A, B, "1001", 1.5)
    cut.write_bytes(cut.read_bytes()[:-1])  # half a sample
    os.utime(cut, (1, 1))
    write(folders.done, T, "1798811200.1", "1798811200.1", "1798811200.2", "queue", kind="never")
    old_enough(folders)
    assert work(folders, ami) == 2
    found = {r.state: r for r in rows()}
    assert set(found) == {"incomplete", "silent"}
    assert found["incomplete"].duration_ms == 1499
    assert (found["silent"].folder, found["silent"].parts) == ("", [{"at": 0, "never": "queue"}])


def test_a_failure_keeps_everything(folders, ami, monkeypatch):
    a_call(folders)
    old_enough(folders)

    async def broken(*_args):
        raise rec.CompressError("no")

    monkeypatch.setattr(rec, "compress", broken)
    assert work(folders, ami) == 0
    assert rows() == [] and len(list(folders.taken.iterdir())) == 5


def test_age(folders, ami):
    a_call(folders)
    old_enough(folders)
    work(folders, ami)
    (row,) = rows()
    day = datetime.fromtimestamp(T / 1000, UTC)
    assert work(folders, ami, "delete_old", day + timedelta(days=89)) == 0
    assert work(folders, ami, "delete_old", day + timedelta(days=91)) == 1
    assert rows() == [] and not folders.files(row.folder).exists()
    # A restored database may not know a recording that is still there.
    folders.files(row.folder).mkdir()
    assert work(folders, ami, "delete_old", day + timedelta(days=89)) == 0
    assert folders.files(row.folder).exists()
    # Audio that could not be finished, with Asterisk not answering, is not kept longer either.
    a_call(folders)
    old_enough(folders)
    left = write(folders.taken, T, D, D, B2, "1003")
    os.utime(left, (1, 1))
    ami.down = True
    assert work(folders, ami, "delete_old", day + timedelta(days=89)) == 0
    assert left.exists() and folders.files(row.folder).exists()
    assert work(folders, ami, "delete_old", day + timedelta(days=91)) == 0
    assert not folders.files(row.folder).exists()
    assert not any(any(f.iterdir()) for f in (folders.live, folders.done, folders.taken))


def test_settings_and_room(client, folders, ami, monkeypatch):
    client.app.state.settings.recordings_dir = str(folders.calls.parent)
    admin = as_user(client, "admin")
    url = "/api/recordings/settings"
    now = admin.get(url).json()
    assert (now["all"], now["keep_days"], now["max_gb"], now["used_bytes"]) == (False, 90, 20, 0)
    on = {"all": True, "keep_days": 30, "max_gb": 1}
    refused = admin.put(url, json=on)
    assert refused.json()["error"]["code"] == "recording.law_not_confirmed"
    changed = admin.put(url, json=on | {"law_confirmed": True})
    assert (changed.json()["all"], changed.json()["keep_days"]) == (True, 30)
    assert admin.put(url, json=on | {"max_gb": 2}).status_code == 200  # it is on already
    for bad in ({"keep_days": 0}, {"keep_days": 4000}, {"max_gb": 0}):
        assert admin.put(url, json=on | bad).status_code == 422

    monkeypatch.setattr(rec, "RESERVE", 0)
    work(folders, ami, "renew")
    assert folders.sign.exists()
    monkeypatch.setattr(rec, "GIB", 20_000)  # the limit is now 40 kB
    write(folders.live, T, A, A, B, "1001", 1)
    assert admin.get(url).json()["level"] == "near"
    work(folders, ami, "renew")
    assert folders.sign.exists()
    write(folders.live, T, A, B, A, "1002", 1)
    assert admin.get(url).json()["level"] == "limit"
    work(folders, ami, "renew")
    assert not folders.sign.exists()
    monkeypatch.setattr(rec, "RESERVE", 1 << 60)
    assert admin.get(url).json()["level"] == "disk"

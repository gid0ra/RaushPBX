"""Hold music API against real PostgreSQL + Redis (ffmpeg for audio)."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx import music
from rpbx.asterisk.apply import _music, _queues, _resolver
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog

from .conftest import TEST_DATABASE_URL
from .test_sounds_unit import needs_ffmpeg, tone_wav
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def sounds_dir(tmp_path):
    path = tmp_path / "sounds"
    path.mkdir()
    return path


@pytest.fixture
def client(settings, sounds_dir):
    settings.sounds_dir = str(sounds_dir)
    with TestClient(create_app(settings)) as c:
        yield c


def _code(resp):
    return resp.status_code, resp.json()["error"]["code"]


def _new(admin, name="Calm"):
    resp = admin.post("/api/music", json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _upload(c, music_id, data=None, name="song.wav"):
    data = tone_wav(1) if data is None else data
    return c.post(f"/api/music/{music_id}/tracks", files={"file": (name, data, "audio/wav")})


def _queue(admin, number="2200", **kw):
    admin.post("/api/extensions", json={"number": "1001", "display_name": "Desk"})
    body = {"number": number, "name": "Support", "members": ["1001"], **kw}
    return admin.post("/api/queues", json=body)


def _rendered(sounds_dir):
    return _rendered_with(sounds_dir, ())


def _rendered_with(sounds_dir, tunes):
    async def run():
        engine = make_engine(TEST_DATABASE_URL)
        try:
            async with make_sessionmaker(engine)() as db:
                found = await _music(db, str(sounds_dir), tunes)
                ids = {m.id for m in found}
                queues = await _queues(db, {"1001"}, _resolver({"1001"}, set()), ids)
                return found, {q.number: q.music_id for q in queues}
        finally:
            await engine.dispose()

    return asyncio.run(run())


@needs_ffmpeg
def test_library(client, sounds_dir):
    admin = login(client, "admin")
    empty = admin.get("/api/music").json()
    assert empty == {"music": [], "hold_music_id": None, "new_queue_music_id": None, "used_bytes": 0,
                     "max_bytes": 100 * 1024 * 1024}  # fmt: skip
    mid = _new(admin, "  Calm  music ")
    _upload(admin, mid, name="One.wav")
    resp = _upload(admin, mid, tone_wav(2), "Two.wav")
    assert resp.status_code == 201, resp.text
    row = resp.json()
    assert row["name"] == "Calm music" and row["shuffle"] is False
    assert [(t["label"], t["duration_ms"]) for t in row["tracks"]] == [("One", 1000), ("Two", 2000)]
    files = list(music.folder(sounds_dir).glob("*.wav"))
    assert admin.get("/api/music").json()["used_bytes"] == sum(f.stat().st_size for f in files)
    one, two = (t["id"] for t in row["tracks"])

    audio = admin.get(f"/api/music/{mid}/tracks/{one}/audio")
    assert audio.status_code == 200 and audio.content[:4] == b"RIFF"

    url = f"/api/music/{mid}"
    row = admin.patch(url, json={"tracks": [two, one], "shuffle": True, "name": "Soft"}).json()
    assert [t["id"] for t in row["tracks"]] == [two, one]
    assert (row["shuffle"], row["name"]) == (True, "Soft")
    for wrong in ([one], [one, one], [one, two, 999]):
        assert _code(admin.patch(url, json={"tracks": wrong})) == (409, "music.tracks_changed")
    assert _code(admin.patch(url, json={"name": "a;b"})) == (422, "sound.invalid_label")
    row = admin.patch(f"{url}/tracks/{one}", json={"label": "First"}).json()
    assert [t["label"] for t in row["tracks"]] == ["Two", "First"]

    row = admin.delete(f"{url}/tracks/{two}").json()
    assert [t["id"] for t in row["tracks"]] == [one]
    assert _code(admin.get(f"{url}/tracks/{two}/audio")) == (404, "music.track_not_found")
    assert admin.delete(url).status_code == 204
    assert _code(admin.delete(url)) == (404, "music.not_found")
    assert admin.get("/api/music").json()["used_bytes"] == 0
    # A call may still play them.
    assert len(list(music.folder(sounds_dir).glob("*.wav"))) == 2

    actions = [a.action for a in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert [a for a in actions if a.startswith("music.")] == [
        "music.create", "music.track_add", "music.track_add", "music.update",
        "music.track_update", "music.track_delete", "music.delete",
    ]  # fmt: skip


@needs_ffmpeg
def test_queues_and_hold_choose(client, sounds_dir):
    admin = login(client, "admin")
    a, b = _new(admin, "A"), _new(admin, "B")
    assert _code(_queue(admin, music_id=a)) == (422, "music.empty")
    assert _code(admin.put("/api/music/hold", json={"music_id": a})) == (422, "music.empty")
    assert _code(admin.put("/api/music/hold", json={"music_id": 999})) == (422, "music.not_found")
    _upload(admin, a)
    _upload(admin, b)
    assert _queue(admin, music_id=a).json()["music_id"] == a
    assert _queue(admin, "2201", music_id=b).json()["music_id"] == b
    assert _queue(admin, "2202").json()["music_id"] is None
    library = admin.put("/api/music/hold", json={"music_id": b}).json()
    assert library["hold_music_id"] == b
    assert [(m["queues"], m["hold"]) for m in library["music"]] == [
        (["2200"], False),
        (["2201"], True),
    ]
    found, queues = _rendered(sounds_dir)
    assert {m.id for m in found} == {a, b}
    assert queues == {"2200": a, "2201": b, "2202": None}

    # In use: neither the music nor its last track can go.
    track = library["music"][0]["tracks"][0]["id"]
    assert _code(admin.delete(f"/api/music/{a}")) == (409, "music.in_use")
    assert _code(admin.delete(f"/api/music/{a}/tracks/{track}")) == (409, "music.in_use")

    # A program that does not know the field keeps the choice; null is the standard music.
    body = {"name": "Support", "members": ["1001"]}
    assert admin.put("/api/queues/2200", json=body).json()["music_id"] == a
    assert admin.put("/api/queues/2200", json={**body, "music_id": None}).json()["music_id"] is None
    assert admin.delete(f"/api/music/{a}").status_code == 204
    assert _code(admin.delete(f"/api/music/{b}")) == (409, "music.in_use")  # queue and hold
    admin.put("/api/queues/2201", json={**body, "music_id": None})
    assert _code(admin.delete(f"/api/music/{b}")) == (409, "music.in_use")  # still hold
    assert admin.put("/api/music/hold", json={"music_id": None}).json()["hold_music_id"] is None
    assert admin.delete(f"/api/music/{b}").status_code == 204


@needs_ffmpeg
def test_missing_files_fall_back_to_the_standard_music(client, sounds_dir):
    admin = login(client, "admin")
    mid = _new(admin)
    _upload(admin, mid)
    _upload(admin, mid)
    _queue(admin, music_id=mid)
    first, second = music.folder(sounds_dir).glob("*.wav")
    first.unlink()
    found, queues = _rendered(sounds_dir)
    assert [m.files for m in found] == [(second.stem,)] and queues == {"2200": mid}
    second.unlink()
    assert _rendered(sounds_dir) == ([], {"2200": None})


@needs_ffmpeg
def test_limits(client, sounds_dir, monkeypatch):
    admin = login(client, "admin")
    mid = _new(admin)
    assert _code(_upload(admin, mid, b"<html>")) == (422, "sound.unsupported_format")
    silent = b"RIFF" + b"\x24\x80\x00\x00" + tone_wav(1, 8000, 1)[8:44] + b"\0" * 32000
    assert _code(_upload(admin, mid, silent)) == (422, "music.silent")
    monkeypatch.setattr(music, "MAX_UPLOAD_BYTES", 1000)
    assert _code(_upload(admin, mid)) == (413, "music.too_large")
    monkeypatch.undo()
    assert _code(_upload(admin, 999)) == (404, "music.not_found")
    monkeypatch.setattr(music, "MAX_LIBRARY_BYTES", 20_000)  # a second is 16 kB
    assert _upload(admin, mid).status_code == 201
    assert _code(_upload(admin, mid)) == (409, "music.library_full")
    monkeypatch.undo()
    monkeypatch.setattr(music, "MAX_TRACKS", 1)
    assert _code(_upload(admin, mid)) == (409, "music.too_many_tracks")
    # Nothing is left of the refused ones.
    assert len(list(music.folder(sounds_dir).iterdir())) == 1


@needs_ffmpeg
def test_operator_only_reads(client):
    admin = login(client, "admin")
    mid = _new(admin)
    track = _upload(admin, mid).json()["tracks"][0]["id"]
    admin.post("/api/auth/logout")
    assert client.get("/api/music").status_code == 401
    oper = login(client, "oper")
    url = f"/api/music/{mid}"
    assert oper.get("/api/music").status_code == 200
    assert oper.get(f"{url}/tracks/{track}/audio").status_code == 200
    for resp in (
        oper.post("/api/music", json={"name": "x"}),
        oper.patch(url, json={"name": "x"}),
        oper.delete(url),
        oper.put("/api/music/hold", json={"music_id": mid}),
        _upload(oper, mid),
        oper.patch(f"{url}/tracks/{track}", json={"label": "x"}),
        oper.delete(f"{url}/tracks/{track}"),
    ):
        assert resp.status_code == 403

"""Sound library API and phone recordings against real PostgreSQL + Redis (ffmpeg for audio)."""

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx import sounds
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AppSetting, AuditLog, Sound

from .conftest import TEST_DATABASE_URL
from .test_sounds_unit import needs_ffmpeg, tone_wav
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def dirs(tmp_path):
    s, r = tmp_path / "sounds", tmp_path / "recordings"
    s.mkdir()
    r.mkdir()
    return s, r


@pytest.fixture
def client(settings, dirs):
    settings.sounds_dir, settings.recordings_dir = str(dirs[0]), str(dirs[1])
    with TestClient(create_app(settings)) as c:
        yield c


def _upload(c, sound_id, data, name="a.wav"):
    return c.put(f"/api/sounds/{sound_id}/audio", files={"file": (name, data, "audio/wav")})


def test_sound_lifecycle(client, dirs):
    admin = login(client, "admin")
    resp = admin.post("/api/sounds", json={"label": "  Main  greeting "})
    assert resp.status_code == 201
    sound = resp.json()
    assert sound["label"] == "Main greeting"
    assert sound["duration_ms"] is None
    assert sound["asterisk_name"] == f"rpbx/sound-{sound['id']}"
    sid = sound["id"]
    assert admin.get(f"/api/sounds/{sid}/audio").json()["error"]["code"] == "sound.no_audio"
    assert admin.post("/api/sounds", json={"label": "a;b"}).json()["error"]["code"] == (
        "sound.invalid_label"
    )

    # Not audio, too large.
    resp = _upload(admin, sid, b"<html>hello</html>")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "sound.unsupported_format"
    resp = _upload(admin, sid, b"RIFF" + b"\x00" * (sounds.MAX_UPLOAD_BYTES))
    assert resp.status_code == 413

    renamed = admin.patch(f"/api/sounds/{sid}", json={"label": "Welcome"}).json()
    assert renamed["label"] == "Welcome"
    assert [s["label"] for s in admin.get("/api/sounds").json()] == ["Welcome"]

    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get("/api/sounds").status_code == 200
    assert oper.post("/api/sounds", json={"label": "x"}).status_code == 403
    assert oper.patch(f"/api/sounds/{sid}", json={"label": "x"}).status_code == 403
    assert _upload(oper, sid, tone_wav(1)).status_code == 403
    assert oper.put(f"/api/sounds/{sid}/recording", json={"extension": "1001"}).status_code == 403
    assert oper.delete(f"/api/sounds/{sid}").status_code == 403
    oper.post("/api/auth/logout")

    admin = login(client, "admin")
    assert admin.delete(f"/api/sounds/{sid}").status_code == 204
    assert admin.get(f"/api/sounds/{sid}").status_code == 404
    actions = [r.action for r in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert [a for a in actions if a.startswith("sound.")] == [
        "sound.create",
        "sound.update",
        "sound.delete",
    ]


@needs_ffmpeg
def test_upload_and_play(client, dirs):
    admin = login(client, "admin")
    sid = admin.post("/api/sounds", json={"label": "Hello"}).json()["id"]
    resp = _upload(admin, sid, tone_wav(1.2))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "upload"
    assert body["version"] == 1
    assert 1100 <= body["duration_ms"] <= 1300
    assert sorted(p.name for p in dirs[0].iterdir()) == [f"sound-{sid}.wav", f"sound-{sid}.wav16"]
    audio = admin.get(f"/api/sounds/{sid}/audio?v=1")
    assert audio.status_code == 200
    assert audio.headers["content-type"] == "audio/wav"
    assert audio.content[:4] == b"RIFF"
    # A broken file keeps the previous audio.
    assert _upload(admin, sid, b"RIFF\x00\x00\x00\x00WAVEjunk").status_code == 422
    assert admin.get(f"/api/sounds/{sid}").json()["version"] == 1
    assert admin.delete(f"/api/sounds/{sid}").status_code == 204
    assert list(dirs[0].iterdir()) == []


def _make_extension(admin, number="1001"):
    resp = admin.post("/api/extensions", json={"number": number, "display_name": "Desk"})
    assert resp.status_code == 201, resp.text


async def _import(dirs, now=None):
    engine = make_engine(TEST_DATABASE_URL)
    changes = []
    try:
        n = await sounds.import_recordings(
            make_sessionmaker(engine), dirs[0], dirs[1], lambda: changes.append(1), now=now
        )
    finally:
        await engine.dispose()
    return n, len(changes)


def _token() -> str:
    rows = asyncio.run(_query(select(AppSetting).where(AppSetting.key == sounds.RECORDING_KEY)))
    return rows[0].value["token"]


def test_record_by_phone_arming(client, dirs):
    admin = login(client, "admin")
    sid = admin.post("/api/sounds", json={"label": "Closed"}).json()["id"]
    resp = admin.put(f"/api/sounds/{sid}/recording", json={"extension": "1001"})
    assert resp.json()["error"]["code"] == "sound.invalid_extension"
    _make_extension(admin)
    rec = admin.put(f"/api/sounds/{sid}/recording", json={"extension": "1001"}).json()
    assert rec["sound_id"] == sid and rec["extension"] == "1001"
    assert "token" not in rec
    first = _token()
    admin.put(f"/api/sounds/{sid}/recording", json={"extension": "1001"})
    assert _token() != first  # every arming has its own token
    assert admin.get("/api/sounds/recording").json()["sound_id"] == sid
    assert admin.delete("/api/sounds/recording").status_code == 204
    assert admin.get("/api/sounds/recording").json() is None
    # Deleting the armed sound disarms.
    admin.put(f"/api/sounds/{sid}/recording", json={"extension": "1001"})
    admin.delete(f"/api/sounds/{sid}")
    assert admin.get("/api/sounds/recording").json() is None


@needs_ffmpeg
def test_phone_recording_is_imported(client, dirs):
    admin = login(client, "admin")
    _make_extension(admin)
    sid = admin.post("/api/sounds", json={"label": "Closed"}).json()["id"]
    other = admin.post("/api/sounds", json={"label": "Other"}).json()["id"]
    recordings: Path = dirs[1]
    tone = tone_wav(1, rate=8000, channels=1)
    # Not armed: removed, nothing imported.
    (recordings / f"{sid}-123456789-1.ok.wav").write_bytes(tone)
    assert asyncio.run(_import(dirs)) == (0, 0)
    assert [p.name for p in recordings.iterdir()] == ["calls"]  # recordings of calls

    admin.put(f"/api/sounds/{sid}/recording", json={"extension": "1001"})
    old = _token()
    admin.put(f"/api/sounds/{sid}/recording", json={"extension": "1001"})
    token = _token()
    # Not kept yet; from an earlier arming; for another sound; without a token.
    (recordings / f"{sid}-{token}-2.wav").write_bytes(tone)
    (recordings / f"{sid}-{old}-3.ok.wav").write_bytes(tone)
    (recordings / f"{other}-{token}-4.ok.wav").write_bytes(tone)
    (recordings / f"{sid}--5.ok.wav").write_bytes(tone)
    assert asyncio.run(_import(dirs)) == (0, 0)
    left = [f"{sid}--5.ok.wav", f"{sid}-{token}-2.wav"]  # removed only once they are old
    assert sorted(p.name for p in recordings.iterdir()) == [*left, "calls"]
    (recordings / f"{sid}-{token}-6.ok.wav").write_bytes(tone_wav(2, rate=8000, channels=1))
    assert asyncio.run(_import(dirs)) == (1, 1)
    assert sorted(p.name for p in recordings.iterdir()) == [*left, "calls"]
    sound = admin.get(f"/api/sounds/{sid}").json()
    assert sound["source"] == "phone" and 1900 <= sound["duration_ms"] <= 2100
    assert admin.get(f"/api/sounds/{other}").json()["duration_ms"] is None
    assert admin.get("/api/sounds/recording").json() is None
    rows = asyncio.run(_query(select(AuditLog).where(AuditLog.action == "sound.record")))
    assert rows[0].details["extension"] == "1001"

    # An unkept recording is removed once it is old.
    assert asyncio.run(_import(dirs, now=10**10)) == (0, 0)
    assert [p.name for p in recordings.iterdir()] == ["calls"]  # recordings of calls
    assert asyncio.run(_query(select(Sound))) != []

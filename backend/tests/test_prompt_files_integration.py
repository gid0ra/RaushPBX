"""Replacing single system prompts over the API."""

import asyncio
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from rpbx import prompt_files, sounds
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AppSetting, AuditLog

from .test_sounds_unit import needs_ffmpeg, tone_wav
from .test_trunks_integration import (  # noqa: F401
    TEST_DATABASE_URL,
    _clean,
    _query,
    _schema,
    login,
)
from .test_voices_unit import package, wav

pytestmark = pytest.mark.integration

VOICE = "test-one"
URL = f"/api/prompts/files/{VOICE}"
INVALID, THREE = 2, 89  # pbx-invalid and digits/3


@pytest.fixture
def client(settings, tmp_path):
    settings.voices_dir = str(tmp_path / "packages")
    settings.sounds_dir = str(tmp_path / "sounds")
    (tmp_path / "sounds").mkdir()
    files = ["pbx-invalid", "vm-goodbye", "digits/3", "digits/4", "vm-messages"]
    package(tmp_path / "packages", VOICE, language="fa", files=files, sample=["digits/3"])
    with TestClient(create_app(settings)) as c:
        yield c


def _code(resp):
    return resp.status_code, resp.json()["error"]["code"]


def _prompt(c, no, url=URL):
    return next(p for p in c.get(url).json()["prompts"] if p["no"] == no)


def _upload(c, no=INVALID, data=None, name="a.wav"):
    data = tone_wav(1.0) if data is None else data
    return c.post(f"{URL}/{no}/upload", files={"file": (name, data, "audio/wav")})


def test_the_list(client):
    admin = login(client, "admin")
    data = admin.get(URL).json()
    assert data["language"] == "fa" and len(data["prompts"]) == 255
    first = _prompt(admin, INVALID)
    assert (first["name"], first["state"], first["has_audio"]) == ("pbx-invalid", "default", True)
    assert first["text"].startswith("شماره") and not first["can_go_back"]
    assert _prompt(admin, 1)["state"] == "missing"
    assert data["percent"] == 100 * 4 // 255
    english = admin.get("/api/prompts/files/asterisk-en").json()
    assert english["percent"] == 100 and english["prompts"][0]["text"].startswith("I am sorry")
    assert admin.get(f"{URL}/{INVALID}/audio/current").content == wav(1000)
    assert _code(admin.get(f"{URL}/1/audio/current")) == (404, "prompts.no_audio")
    assert _code(admin.get(f"{URL}/254/audio/current")) == (404, "prompts.unknown")
    assert _code(admin.get("/api/prompts/files/gone")) == (404, "prompts.voice_not_installed")


@needs_ffmpeg
def test_replace_after_listening_and_go_back(client, tmp_path):
    admin = login(client, "admin")
    waiting = _upload(admin)
    assert waiting.status_code == 201
    sound = waiting.json()
    assert _prompt(admin, INVALID)["state"] == "default"  # callers still hear the old one
    before = admin.get(f"/api/prompts/pending/{sound['token']}/before").content
    after = admin.get(f"/api/prompts/pending/{sound['token']}/after").content
    assert before[:4] == after[:4] == b"RIFF" and before != after
    use = f"/api/prompts/pending/{sound['token']}/use"
    assert admin.post(use, json={"prepared": True}).status_code == 204
    assert _code(admin.post(use, json={"prepared": True})) == (404, "prompts.pending_gone")
    assert _prompt(admin, INVALID)["state"] == "replaced"
    assert admin.get(f"{URL}/{INVALID}/audio/current").content == after
    assert admin.get(f"{URL}/{INVALID}/audio/default").content == wav(1000)

    assert admin.post(f"{URL}/{INVALID}/previous").status_code == 204
    now = _prompt(admin, INVALID)
    assert (now["state"], now["can_go_back"]) == ("default", True)
    assert admin.post(f"{URL}/{INVALID}/previous").status_code == 204
    assert admin.get(f"{URL}/{INVALID}/audio/current").content == after
    assert admin.post(f"{URL}/{INVALID}/default").status_code == 204
    assert _prompt(admin, INVALID)["state"] == "default"

    dropped = _upload(admin).json()["token"]
    assert admin.delete(f"/api/prompts/pending/{dropped}").status_code == 204
    assert _code(admin.get(f"/api/prompts/pending/{dropped}/after")) == (
        404, "prompts.pending_gone"
    )  # fmt: skip
    piece = _upload(admin, THREE).json()["token"]
    admin.post(f"/api/prompts/pending/{piece}/use", json={"prepared": False})
    assert _prompt(admin, THREE)["state"] == "waiting"

    entries = asyncio.run(
        _query(select(AuditLog).where(AuditLog.action.like("prompt.%")).order_by(AuditLog.id))
    )
    assert [e.action for e in entries] == [
        "prompt.replace", "prompt.previous", "prompt.previous", "prompt.default", "prompt.replace"
    ]  # fmt: skip
    assert entries[0].target == f"prompt:{VOICE}/pbx-invalid"


def _arm(c, no=INVALID):
    return c.post(f"{URL}/{no}/recording", json={"extension": "1001"})


def _recorded(tmp_path, data):
    """What Asterisk leaves after *77 and the key 1; then the import runs."""
    rec = _query(select(AppSetting).where(AppSetting.key == sounds.RECORDING_KEY))
    value = asyncio.run(rec)[0].value
    folder = tmp_path / "recordings"
    folder.mkdir(exist_ok=True)
    (folder / f"{value['sound_id']}-{value['token']}-17.ok.wav").write_bytes(data)

    async def run():
        engine = make_engine(TEST_DATABASE_URL)
        try:
            return await sounds.import_recordings(
                make_sessionmaker(engine), tmp_path / "sounds", folder, lambda: None
            )
        finally:
            await engine.dispose()

    assert asyncio.run(run()) == 1
    assert not list(folder.iterdir())


def test_arming_a_phone_for_a_prompt(client):
    admin = login(client, "admin")
    assert _code(_arm(admin)) == (422, "sound.invalid_extension")
    admin.post("/api/extensions", json={"number": "1001", "display_name": "Desk"})
    first = _arm(admin).json()["token"]
    assert admin.get(f"/api/prompts/pending/{first}").json() is None
    assert admin.get("/api/sounds/recording").json() is None  # nothing of the sound library
    second = _arm(admin).json()["token"]
    assert _code(admin.get(f"/api/prompts/pending/{first}")) == (409, "prompts.recording_over")
    assert admin.delete(f"/api/prompts/pending/{second}").status_code == 204
    assert _code(admin.get(f"/api/prompts/pending/{second}")) == (404, "prompts.pending_gone")
    assert asyncio.run(_query(select(AppSetting).where(
        AppSetting.key == sounds.RECORDING_KEY))) == []  # fmt: skip


@needs_ffmpeg
def test_recorded_on_a_phone_and_used_after_listening(client, tmp_path):
    admin = login(client, "admin")
    admin.post("/api/extensions", json={"number": "1001", "display_name": "Desk"})
    token = _arm(admin).json()["token"]
    _recorded(tmp_path, tone_wav(1.0))
    assert _prompt(admin, INVALID)["state"] == "default"
    sound = admin.get(f"/api/prompts/pending/{token}").json()
    assert sound["token"] == token and sound["before"]["duration_ms"] > 900
    assert admin.get(f"/api/prompts/pending/{token}/after").content[:4] == b"RIFF"
    use = admin.post(f"/api/prompts/pending/{token}/use", json={"prepared": True})
    assert use.status_code == 204 and _prompt(admin, INVALID)["state"] == "replaced"

    token = _arm(admin).json()["token"]
    _recorded(tmp_path, tone_wav(61, 8000, 1))
    assert _code(admin.get(f"/api/prompts/pending/{token}")) == (422, "prompts.too_long")


def test_the_recording_sheet(client):
    admin = login(client, "admin")
    resp = admin.get(f"{URL}/sheet.xlsx?lang=fa")
    book = load_workbook(io.BytesIO(resp.content))
    rows = list(book.worksheets[0].iter_rows(values_only=True))
    assert len(rows) == 256 and book.worksheets[0].sheet_view.rightToLeft
    assert rows[2][:2] == ("002.wav", "pbx-invalid.wav") and rows[2][2].startswith("شماره")
    missing = admin.get(f"{URL}/sheet.xlsx?missing=true").content
    names = [r[1] for r in load_workbook(io.BytesIO(missing)).worksheets[0].values]
    assert len(names) == 252 and "pbx-invalid.wav" not in names


@needs_ffmpeg
def test_files_that_cannot_be_used(client, tmp_path):
    admin = login(client, "admin")
    assert _code(_upload(admin, data=b"<html>")) == (422, "prompts.unsupported_format")
    assert _code(_upload(admin, data=b"RIFF0000WAVEjunk")) == (422, "sound.invalid_file")
    assert _code(_upload(admin, data=tone_wav(61, 8000, 1))) == (422, "prompts.too_long")
    big = b"RIFF" + bytes(prompt_files.MAX_UPLOAD_BYTES)
    assert _code(_upload(admin, data=big)) == (413, "sound.too_large")
    assert not list((tmp_path / "sounds" / "prompts" / ".pending").iterdir())


def test_only_for_admins(client):
    token = "0" * 32
    operator = login(client, "oper")
    for method, url in [
        ("GET", URL),
        ("GET", f"{URL}/2/audio/current"),
        ("POST", f"{URL}/2/upload"),
        ("POST", f"{URL}/2/recording"),
        ("GET", f"{URL}/sheet.xlsx"),
        ("GET", f"/api/prompts/pending/{token}"),
        ("POST", f"{URL}/2/previous"),
        ("POST", f"{URL}/2/default"),
        ("GET", f"/api/prompts/pending/{token}/after"),
        ("POST", f"/api/prompts/pending/{token}/use"),
        ("DELETE", f"/api/prompts/pending/{token}"),
    ]:
        assert operator.request(method, url).status_code == 403, url
    assert _code(login(client, "admin").post(f"{URL}/2/previous")) == (409, "prompts.no_previous")


def test_call_settings_name_the_messages_without_sound(client):
    admin = login(client, "admin")
    url = "/api/settings/calls"
    assert admin.get(url).json()["call_messages_missing"] == []  # English
    assert admin.put("/api/prompts", json={"voice": VOICE}).status_code == 200
    names = ["rpbx-busy", "rpbx-no-answer", "rpbx-offline", "all-circuits-busy-now"]
    assert admin.get(url).json()["call_messages_missing"] == names

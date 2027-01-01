"""Own voices and ZIP files over the API."""

import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from rpbx.main import create_app

from .test_sounds_unit import needs_ffmpeg, tone_wav
from .test_trunks_integration import _clean, _schema, login  # noqa: F401
from .test_voices_unit import package

pytestmark = pytest.mark.integration

NEW = {"name": "Office", "language": "fa", "gender": "male", "source": "A speaker", "license": ""}


@pytest.fixture
def client(settings, tmp_path):
    settings.voices_dir = str(tmp_path / "packages")
    settings.sounds_dir = str(tmp_path / "sounds")
    (tmp_path / "sounds").mkdir()
    package(tmp_path / "packages", "test-one", language="fa", files=["digits/3"],
            sample=["digits/3"])  # fmt: skip
    with TestClient(create_app(settings)) as c:
        yield c


def _code(resp):
    return resp.status_code, resp.json()["error"]["code"]


def _zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def _report(c, token):
    for _ in range(100):
        report = c.get(f"/api/prompts/zips/{token}").json()
        if not report["working"]:
            return report
        time.sleep(0.1)
    raise AssertionError("the check did not end")


def test_add_and_delete(client):
    admin = login(client, "admin")
    voice = admin.post("/api/prompts/voices", json=NEW)
    assert voice.status_code == 201
    voice = voice.json()["id"]
    shown = next(v for v in admin.get("/api/prompts").json()["voices"] if v["id"] == voice)
    assert (shown["own"], shown["names"], shown["source"]) == (True, {"en": "Office"}, "A speaker")
    assert admin.get(f"/api/prompts/files/{voice}").json()["percent"] == 0
    assert admin.put("/api/prompts", json={"voice": voice}).status_code == 200
    assert _code(admin.delete(f"/api/prompts/voices/{voice}")) == (409, "prompts.voice_in_use")
    admin.put("/api/prompts", json={"voice": "asterisk-en"})
    assert admin.delete(f"/api/prompts/voices/{voice}").status_code == 204
    assert _code(admin.delete("/api/prompts/voices/test-one")) == (409, "prompts.voice_not_own")
    for wrong in ({"name": " "}, {"name": "a\nb"}, {"language": "../"}):
        assert admin.post("/api/prompts/voices", json=NEW | wrong).status_code == 422


@needs_ffmpeg
def test_zip_from_upload_to_use(client):
    admin = login(client, "admin")
    voice = admin.post("/api/prompts/voices", json=NEW).json()["id"]
    url = f"/api/prompts/voices/{voice}/zip"
    data = _zip({"pr/pbx-invalid.wav": tone_wav(1.0), "pr/digits/3.wav": b"RIFF0000WAVEjunk",
                 "pr/other.wav": b"a", "pr/a.pk": b"a"})  # fmt: skip
    token = admin.post(url, content=data)
    assert token.status_code == 202
    token = token.json()["token"]
    report = _report(admin, token)
    assert [(p["name"], p["error"]) for p in report["prompts"]] == [
        ("pbx-invalid", None), ("digits/3", "sound.invalid_file")
    ]  # fmt: skip
    assert (report["unknown"], report["ignored"], report["missing"]) == (["pr/other.wav"], 1, 254)
    assert admin.get(f"/api/prompts/files/{voice}").json()["percent"] == 0
    assert admin.get(f"/api/prompts/zips/{token}/2/after").content[:4] == b"RIFF"
    assert _code(admin.get(f"/api/prompts/zips/{token}/1/after")) == (404, "prompts.no_audio")
    assert admin.post(f"/api/prompts/zips/{token}/use", json={"prepared": True}).status_code == 204
    states = {p["name"]: p["state"] for p in
              admin.get(f"/api/prompts/files/{voice}").json()["prompts"]}  # fmt: skip
    assert states["pbx-invalid"] == "replaced" and states["digits/3"] == "missing"

    token = admin.post(url, content=data).json()["token"]
    assert _report(admin, token)["prompts"][0]["replaces"]
    assert admin.delete(f"/api/prompts/zips/{token}").status_code == 204
    assert _code(admin.get(f"/api/prompts/zips/{token}")) == (404, "prompts.pending_gone")


def test_refused_zip_files_leave_nothing(client, tmp_path):
    admin = login(client, "admin")
    voice = admin.post("/api/prompts/voices", json=NEW).json()["id"]
    url = f"/api/prompts/voices/{voice}/zip"
    assert _code(admin.post(url, content=b"no zip")) == (422, "prompts.zip_refused")
    assert _code(admin.post(url, content=_zip({"../a.wav": b""}))) == (422, "prompts.zip_refused")
    other = admin.post("/api/prompts/voices/test-one/zip", content=_zip({"a.wav": b""}))
    assert _code(other) == (409, "prompts.voice_not_own")
    assert not list((tmp_path / "sounds" / "prompts" / ".pending").iterdir())


def test_only_for_admins(client):
    token = "0" * 32
    operator = login(client, "oper")
    for method, url in [
        ("POST", "/api/prompts/voices"),
        ("DELETE", "/api/prompts/voices/own-00000000"),
        ("POST", "/api/prompts/voices/own-00000000/zip"),
        ("GET", f"/api/prompts/zips/{token}"),
        ("GET", f"/api/prompts/zips/{token}/1/after"),
        ("POST", f"/api/prompts/zips/{token}/use"),
        ("DELETE", f"/api/prompts/zips/{token}"),
    ]:
        assert operator.request(method, url).status_code == 403, url

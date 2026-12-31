"""Choosing the voice of the system prompts, in the settings and in the first setup."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.main import create_app
from rpbx.models import AuditLog

from .test_auth_integration import _reset, _schema, login  # noqa: F401
from .test_setup_integration import (  # noqa: F401
    LAN,
    VIA_NGINX,
    _new_device,
    admin_cli,
    body,
    error,
    sql,
)
from .test_trunks_integration import _query
from .test_voices_unit import package

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings, tmp_path):
    settings.lan_cidr = LAN
    settings.voices_dir = str(tmp_path / "packages")
    settings.sounds_dir = str(tmp_path / "sounds")
    settings.recordings_dir = str(tmp_path / "recordings")
    package(tmp_path / "packages", "test-one")
    package(tmp_path / "packages", "test-two", preselected=True)
    with TestClient(create_app(settings), client=("127.0.0.1", 5000), headers=VIA_NGINX) as c:
        yield c


def test_choose_in_the_first_setup_and_later(client, settings):
    offered = client.get("/api/setup/voices").json()
    assert [v["id"] for v in offered] == ["asterisk-en", "test-one", "test-two"]
    assert offered[2] == {
        "id": "test-two", "language": "xx", "names": {"en": "Voice test-two"}, "gender": None,
        "preselected": True, "computer": False, "own": False, "source": "", "license": "",
    }  # fmt: skip
    r = client.get("/api/setup/voices/test-two/sample")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert r.content[:4] == b"RIFF"
    missing = client.get("/api/setup/voices/asterisk-en/sample")
    assert error(missing) == (404, "prompts.no_sample")
    unknown = client.get("/api/setup/voices/..%2F..%2Fsecret/sample")
    assert unknown.status_code == 404

    code = admin_cli(settings, "setup-code")
    wrong = client.post("/api/setup", json=body(code, voice="gone"))
    assert error(wrong) == (404, "prompts.voice_not_installed")
    assert client.get("/api/setup").json()["needed"] is True
    assert client.post("/api/setup", json=body(code, voice="test-two")).status_code == 204
    # Closed for everybody without an account.
    assert error(client.get("/api/setup/voices")) == (409, "setup.done")
    assert error(client.get("/api/setup/voices/test-two/sample")) == (409, "setup.done")
    assert client.get("/api/prompts").status_code == 401
    assert client.get("/api/prompts/samples/test-two").status_code == 401

    login(client, "nora")
    state = client.get("/api/prompts").json()
    assert (state["voice"], state["suggest"], len(state["voices"])) == ("test-two", False, 3)
    assert client.put("/api/prompts", json={"voice": "test-one"}).json()["voice"] == "test-one"
    gone = client.put("/api/prompts", json={"voice": "gone"})
    assert error(gone) == (404, "prompts.voice_not_installed")
    assert client.get("/api/prompts").json()["voice"] == "test-one"
    assert client.get("/api/prompts/samples/test-one").content[:4] == b"RIFF"


def test_an_installation_from_before_stays_english_and_is_asked_once(client, settings):
    code = admin_cli(settings, "setup-code")
    assert client.post("/api/setup", json=body(code)).status_code == 204  # no voice: English
    sql("DELETE FROM app_settings WHERE key = 'prompts.voice'")  # as before this version
    login(client, "nora")
    state = client.get("/api/prompts").json()
    assert (state["voice"], state["suggest"]) == ("asterisk-en", True)
    assert client.post("/api/prompts/hint").status_code == 204
    state = client.get("/api/prompts").json()
    assert (state["voice"], state["suggest"]) == ("asterisk-en", False)


def test_a_change_is_in_the_audit_log(client, settings):
    import asyncio

    code = admin_cli(settings, "setup-code")
    client.post("/api/setup", json=body(code))
    login(client, "nora")
    for voice in ("test-one", "test-one"):  # the second time nothing changes
        assert client.put("/api/prompts", json={"voice": voice}).status_code == 200
    rows = asyncio.run(_query(select(AuditLog).where(AuditLog.target == "prompts")))
    assert [r.details for r in rows] == [{"voice": {"from": "asterisk-en", "to": "test-one"}}]

"""Ready-made hold music in the API: chosen like other music, never changed."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from rpbx import ready_music
from rpbx.main import create_app

from .test_music_integration import _code, _new, _queue, _rendered_with, _upload, sounds_dir  # noqa: F401
from .test_ready_music_unit import package
from .test_setup_integration import sql
from .test_sounds_unit import needs_ffmpeg
from .test_trunks_integration import _clean, _schema, login  # noqa: F401

pytestmark = [pytest.mark.integration, needs_ffmpeg]


@pytest.fixture
def image(tmp_path):
    asyncio.run(ready_music.build(package(tmp_path / "src"), tmp_path / "image"))
    return tmp_path / "image"


@pytest.fixture
def client(settings, sounds_dir, image):  # noqa: F811
    settings.sounds_dir, settings.music_dir = str(sounds_dir), str(image)
    sql("INSERT INTO music (name, ready) VALUES ('Handpan', 'handpan'), ('Saxophone', 'sax')")
    with TestClient(create_app(settings)) as c:
        yield c


def test_ready_music(client, sounds_dir, image):  # noqa: F811
    login(client, "admin")
    library = client.get("/api/music").json()
    (tune,) = library["music"]  # the one without audio is not offered
    assert tune["ready"]["names"]["en"] == "Handpan" and tune["tracks"] == []
    assert library["used_bytes"] == 0
    # An installation from before: nothing is chosen.
    assert library["hold_music_id"] is None and library["new_queue_music_id"] is None
    url = f"/api/music/{tune['id']}"
    audio = client.get(f"{url}/audio")
    assert audio.status_code == 200 and audio.content == (image / "handpan.wav").read_bytes()

    for refused in (
        client.patch(url, json={"name": "x"}),
        client.delete(url),
        _upload(client, tune["id"]),
    ):
        assert _code(refused) == (409, "music.ready")

    assert _queue(client).json()["music_id"] is None
    assert _queue(client, "2201", music_id=tune["id"]).status_code == 201
    assert client.put("/api/music/hold", json={"music_id": tune["id"]}).json()["hold_music_id"]
    shown = client.get("/api/music").json()["music"][0]
    assert shown["queues"] == ["2201"] and shown["hold"]

    tunes = ready_music.installed(str(image))
    found, queues = _rendered_with(sounds_dir, tunes)
    assert [(m.files, m.folder) for m in found] == [((tunes[0].file,), ".ready-music")]
    assert queues == {"2200": None, "2201": tune["id"]}
    # An image without the audio: the standard music.
    assert _rendered_with(sounds_dir, ()) == ([], {"2200": None, "2201": None})


def test_not_installed_music_cannot_be_chosen(client):
    login(client, "admin")
    sax = client.get("/api/music").json()["music"][0]["id"] + 1
    assert _code(client.put("/api/music/hold", json={"music_id": sax})) == (422, "music.not_found")
    assert _code(client.get(f"/api/music/{sax}/audio")) == (404, "music.not_found")
    own = _new(client)
    assert _code(client.get(f"/api/music/{own}/audio")) == (404, "music.not_found")


def test_new_queues_begin_with_the_music_of_the_setup(client):
    login(client, "admin")
    tune = client.get("/api/music").json()["music"][0]["id"]
    sql("INSERT INTO app_settings SELECT 'music.new_queue', to_jsonb(id) FROM music"
        " WHERE ready = 'handpan'")  # fmt: skip
    assert client.get("/api/music").json()["new_queue_music_id"] == tune
    assert _queue(client).json()["music_id"] == tune
    assert _queue(client, "2201", music_id=None).json()["music_id"] is None  # the standard music

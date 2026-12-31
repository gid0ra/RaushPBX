"""Own voices and taking over a ZIP file in one step."""

import json
import os
import time
from types import SimpleNamespace

import pytest

from rpbx import own_voices, prompt_files, voices
from rpbx.errors import AppError

from .test_voices_unit import package, wav

TEXTS = {"name": "Office", "source": "", "license": ""}


@pytest.fixture
def settings(tmp_path):
    (tmp_path / "sounds").mkdir()
    files = ["pbx-invalid", "digits/3", "vm-messages"]
    package(tmp_path / "packages", "test-one", language="fa", files=files, sample=["digits/3"])
    return SimpleNamespace(
        voices_dir=str(tmp_path / "packages"), sounds_dir=str(tmp_path / "sounds")
    )


def new(settings, tmp_path, language="fa"):
    voice_id = own_voices.create(tmp_path / "sounds", language, "female", TEXTS)
    return voices.find(own_voices.installed(settings), voice_id)


def waiting(tmp_path, voice, files):
    token, folder = own_voices.new_zip(tmp_path / "sounds", voice.id)
    state = own_voices.ZipState(voice.id, working=False, problems={n: [] for n in files})
    for name, value in files.items():
        for version, extra in (("before", 0), ("after", 1)):
            path = folder / version / f"{name}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(wav(value + extra))
    own_voices.save(folder, state)
    return token


def test_an_own_voice_takes_the_rest_from_another_one(settings, tmp_path):
    sounds = tmp_path / "sounds"
    voice = new(settings, tmp_path)
    assert (voice.own, voice.language, voice.gender) == (True, "fa", "female")
    assert voice.rules is not None and len(voice.channel_language) < 39 - len("_queue")
    prompt_files.replace(sounds, voice.id, "pbx-invalid", _file(tmp_path, 7))
    everything = own_voices.installed(settings)
    listed = [p.name for p in prompt_files.listed("fa")]
    own = prompt_files.own_files(sounds, voice.id)
    assert not voices.publish(voice, everything, sounds, own, listed)
    folder = sounds / "voices" / voice.folder_name
    assert (folder / "pbx-invalid.wav").read_bytes() == wav(7)
    assert (folder / "digits" / "3.wav").exists() is False  # the package has not all pieces
    # All pieces recorded: also the silence that nobody records is there.
    for name in listed:
        prompt_files.replace(sounds, voice.id, name, _file(tmp_path, 8))
    own = prompt_files.own_files(sounds, voice.id)
    voices.publish(voice, everything, sounds, own, listed)
    assert (folder / "digits" / "3.wav").read_bytes() == wav(8)
    if "vm-messages" not in listed:
        assert (folder / "vm-messages.wav").read_bytes() == wav(1000)
    assert own_voices.sample(settings, voice)[:4] == b"RIFF"


def _file(tmp_path, value):
    path = tmp_path / "new.wav"
    path.write_bytes(wav(value))
    return path


def test_a_zip_file_is_taken_over_in_one_step(settings, tmp_path):
    sounds = tmp_path / "sounds"
    voice = new(settings, tmp_path)
    prompt_files.replace(sounds, voice.id, "pbx-invalid", _file(tmp_path, 1))
    prompt_files.replace(sounds, voice.id, "vm-goodbye", _file(tmp_path, 2))
    token = waiting(tmp_path, voice, {"pbx-invalid": 10, "digits/3": 20})
    assert own_voices.apply_zip(sounds, token, prepared=True) == (voice.id, 2)
    own = prompt_files.own_files(sounds, voice.id)
    assert {n: p.read_bytes() for n, p in own.items()} == {
        "pbx-invalid": wav(11), "digits/3": wav(21), "vm-goodbye": wav(2)
    }  # fmt: skip
    prompt_files.swap(sounds, voice.id, "pbx-invalid")
    assert prompt_files.own_files(sounds, voice.id)["pbx-invalid"].read_bytes() == wav(1)
    assert not list((sounds / "prompts" / ".pending").iterdir())
    with pytest.raises(AppError):
        own_voices.apply_zip(sounds, token, prepared=True)


def test_an_error_leaves_the_old_sounds(settings, tmp_path, monkeypatch):
    sounds = tmp_path / "sounds"
    voice = new(settings, tmp_path)
    prompt_files.replace(sounds, voice.id, "pbx-invalid", _file(tmp_path, 1))
    token = waiting(tmp_path, voice, {"pbx-invalid": 10, "digits/3": 20})
    pending = sounds / "prompts" / ".pending" / token
    (pending / "after" / "digits" / "3.wav").unlink()
    with pytest.raises(OSError):
        own_voices.apply_zip(sounds, token, prepared=True)
    own = prompt_files.own_files(sounds, voice.id)
    assert {n: p.read_bytes() for n, p in own.items()} == {"pbx-invalid": wav(1)}


def test_a_power_cut_between_the_two_steps(settings, tmp_path, monkeypatch):
    sounds = tmp_path / "sounds"
    voice = new(settings, tmp_path)
    token = waiting(tmp_path, voice, {"pbx-invalid": 10})
    with monkeypatch.context() as m:
        m.setattr(own_voices, "recover", lambda _: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            own_voices.apply_zip(sounds, token, prepared=False)
    assert not (sounds / "prompts" / voice.id).exists()
    prompt_files.tidy(sounds, now=time.time() + 9999)  # must not remove it
    assert voices.find(own_voices.installed(settings), voice.id)
    assert prompt_files.own_files(sounds, voice.id)["pbx-invalid"].read_bytes() == wav(10)


def test_delete_and_tidy(settings, tmp_path):
    sounds = tmp_path / "sounds"
    voice = new(settings, tmp_path, "en")
    published = sounds / "voices" / voice.folder_name
    other = sounds / "voices" / "fa_one"
    for folder in (published, other):
        folder.mkdir(parents=True)
    own_voices.delete(sounds, voice)
    left = own_voices.installed(settings)
    assert voices.find(left, voice.id) is None
    own_voices.tidy_published(sounds, left)
    assert published.is_dir()  # a call may still be using it
    os.utime(published, (1, 1))
    own_voices.tidy_published(sounds, left)
    assert not published.exists() and other.is_dir()
    with pytest.raises(AppError) as e:
        own_voices.delete(sounds, voices.find(left, "test-one"))
    assert e.value.code == "prompts.voice_not_own"


def test_limits_and_descriptions_that_make_no_sense(settings, tmp_path, monkeypatch):
    sounds = tmp_path / "sounds"
    with pytest.raises(AppError) as e:
        own_voices.create(sounds, "xx", None, TEXTS)
    assert e.value.code == "prompts.language_unknown"
    voice = new(settings, tmp_path)
    about = sounds / "prompts" / voice.id / "about.json"
    about.write_text(json.dumps(json.loads(about.read_text()) | {"language": "../x"}))
    assert voices.find(own_voices.installed(settings), voice.id) is None
    monkeypatch.setattr(own_voices, "MAX_OWN", 1)
    with pytest.raises(AppError) as e:
        own_voices.create(sounds, "fa", None, TEXTS)
    assert e.value.code == "prompts.too_many_voices"

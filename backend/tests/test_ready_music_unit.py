"""Ready-made hold music: into the image, and its place for Asterisk."""

import array
import asyncio
import hashlib
import itertools
import json
import math
import subprocess
import wave
from pathlib import Path

import pytest

from rpbx import backup, music, ready_music
from rpbx.asterisk.render import MUSIC_FILE, RenderedMusic, render
from rpbx.config import Settings

from .test_sounds_unit import needs_ffmpeg

REPO_MUSIC = Path(__file__).parents[1] / "music"


def loop_wav(path, rate=44100, seconds=2, channels=2):
    """Waves that fit whole times into the file: played in a round nothing is heard of its end."""
    total = rate * seconds
    one = [
        round(5000 * math.sin(2 * math.pi * 220 * i / rate)
              + 3000 * math.cos(2 * math.pi * 1000.5 * i / rate))
        for i in range(total)
    ]  # fmt: skip
    with wave.open(str(path), "wb") as w:
        w.setparams((channels, 2, rate, 0, "NONE", ""))
        w.writeframes(array.array("h", [x for x in one for _ in range(channels)]).tobytes())


def loop_flac(path):
    wav = path.with_suffix(".wav")
    loop_wav(wav)
    command = ["ffmpeg", "-loglevel", "error", "-i", str(wav), str(path)]
    subprocess.run(command, check=True)  # noqa: S603
    wav.unlink()


def frames(path):
    with wave.open(str(path), "rb") as w:
        assert (w.getframerate(), w.getsampwidth(), w.getnchannels()) == (8000, 2, 1)
        return array.array("h", w.readframes(w.getnframes()))


def package(folder, audio=("handpan",), make=loop_flac):
    """A folder like backend/music, with audio for some of it."""
    (folder / "licenses").mkdir(parents=True)
    (folder / "licenses" / "MUSIC.txt").write_text("CC0")
    entries = []
    for tune in ("handpan", "sax"):
        path = folder / f"{tune}.flac"
        make(path)
        entries.append({
            "id": tune, "names": {"en": tune.title(), "fa": "نام"}, "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })  # fmt: skip
        if tune not in audio:
            path.unlink()
    (folder / "music.json").write_text(json.dumps(entries), encoding="utf-8")
    return folder


@needs_ffmpeg
def test_end_fits_the_beginning_after_the_conversion(tmp_path):
    source, out = tmp_path / "loop.flac", tmp_path / "out.wav"
    loop_flac(source)
    asyncio.run(ready_music.convert(source, out))
    audio = frames(out)
    assert len(audio) == 16022  # Asterisk does not play the last 22
    for played, after in zip(audio[16000:], audio, strict=False):
        assert abs(played - after) <= 2  # the next round
    audio = audio[:16000]
    steps = [abs(b - a) for a, b in itertools.pairwise(audio)]
    # Second differences: a step or a pause at the seam would stand out.
    around = [audio[-3], audio[-2], audio[-1], audio[0], audio[1], audio[2]]
    bend = max(abs(a - 2 * b + c) for a, b, c in zip(around, around[1:], around[2:], strict=False))
    inside = max(abs(a - 2 * b + c) for a, b, c in zip(audio, audio[1:], audio[2:], strict=False))
    assert abs(audio[0] - audio[-1]) <= max(steps) and bend <= inside * 1.02


@needs_ffmpeg
def test_build_install_and_publish(tmp_path):
    source, image, sounds = package(tmp_path / "src"), tmp_path / "image", tmp_path / "sounds"
    sounds.mkdir()
    assert asyncio.run(ready_music.build(source, image)) == ["handpan"]
    assert (image / "licenses" / "MUSIC.txt").is_file()
    (tune,) = ready_music.installed(str(image))  # no audio: not offered
    assert (tune.id, tune.names["fa"], tune.duration_ms) == ("handpan", "نام", 2003)
    ready_music.publish([tune], sounds)
    copy = sounds / ".ready-music" / f"{tune.file}.wav"
    assert copy.read_bytes() == tune.path.read_bytes()
    before = copy.stat().st_mtime_ns
    ready_music.publish([tune], sounds)
    assert copy.stat().st_mtime_ns == before
    # Not in a backup, and a restore leaves it where it is.
    area = backup.Area(sounds)
    assert backup._current(area) == []
    assert not backup._good_name(copy.parent.name)


@needs_ffmpeg
def test_wrong_audio_stops_the_build(tmp_path):
    source = package(tmp_path / "src")
    (source / "handpan.flac").write_bytes(b"other")
    with pytest.raises(ValueError, match="checksum"):
        asyncio.run(ready_music.build(source, tmp_path / "image"))


def test_nothing_installed(tmp_path):
    assert ready_music.installed("") == () == ready_music.installed(str(tmp_path))


def test_description_in_git():
    entries = ready_music.describe(REPO_MUSIC)
    assert [e["id"] for e in entries] == ["handpan", "sax", "harmonica"]
    assert all({"en", "fa"} <= set(e["names"]) for e in entries)
    assert ready_music.PRESELECTED in [e["id"] for e in entries]


@pytest.mark.parametrize(
    "change", [{"id": "../x"}, {"file": "../x.flac"}, {"sha256": "x"}, {"names": {"fa": "x"}}]
)
def test_description_is_checked(tmp_path, change):
    entry = {"id": "a", "names": {"en": "A"}, "file": "a.flac", "sha256": "0" * 64} | change
    (tmp_path / "music.json").write_text(json.dumps([entry]))
    with pytest.raises(ValueError):
        ready_music.describe(tmp_path)


def test_render():
    out = render([], music=[RenderedMusic(4, ("a" * 32,), folder=ready_music.FOLDER)])
    assert f"entry = /var/lib/asterisk/sounds/rpbx/.ready-music/{'a' * 32}\n" in out[MUSIC_FILE]
    with pytest.raises(ValueError):
        RenderedMusic(4, ("a" * 32,), folder="../x")


def test_setting_name():
    assert Settings.model_fields["music_dir"].default == ""
    assert music.HOLD_KEY != ready_music.QUEUE_KEY

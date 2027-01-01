"""Hold music: loudness, files that are no longer used, order, generated configuration."""

import asyncio
import math
import os
import wave
from array import array

import pytest

from rpbx import music, recordings
from rpbx.asterisk.render import (
    MUSIC_FILE,
    PJSIP_FILE,
    QUEUES_FILE,
    RenderedDest,
    RenderedExtension,
    RenderedMusic,
    RenderedQueue,
    RenderedTrunk,
    render,
)
from rpbx.errors import AppError
from rpbx.models import Music, MusicTrack

from .test_sounds_unit import needs_ffmpeg, tone_wav

A, B, C = "a" * 32, "b" * 32, "c" * 32


def _tone(path, parts):
    """``parts``: (seconds, amplitude) of a 440 Hz tone, 8 kHz."""
    audio = array("h")
    for seconds, amplitude in parts:
        audio.extend(
            round(amplitude * math.sin(2 * math.pi * 440 * i / 8000))
            for i in range(int(seconds * 8000))
        )
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(recordings.to_pcm(audio))


def _level(path, start, end):
    with wave.open(str(path)) as w:
        audio = recordings.samples(w.readframes(w.getnframes()))
    part = audio[int(start * 8000) : int(end * 8000)]
    return 10 * math.log10(sum(x * x for x in part) / len(part) / 32768**2), len(audio)


def test_tracks_get_the_same_loudness(tmp_path):
    for name, amplitude in (("quiet", 200), ("loud", 30000)):
        _tone(tmp_path / f"{name}.wav", [(1, amplitude)])
        music.same_loudness(tmp_path / f"{name}.wav", tmp_path / "out.wav")
        level, _ = _level(tmp_path / "out.wav", 0, 1)
        assert level == pytest.approx(music.TARGET_DB, abs=0.2)


def test_silence_in_a_track_stays_and_does_not_count(tmp_path):
    _tone(tmp_path / "a.wav", [(1, 5000), (2, 0), (1, 5000)])
    music.same_loudness(tmp_path / "a.wav", tmp_path / "out.wav")
    level, length = _level(tmp_path / "out.wav", 0, 1)
    assert level == pytest.approx(music.TARGET_DB, abs=0.2)
    assert length == 4 * 8000


def test_loudness_never_clips(tmp_path):
    # Mostly quiet with one short loud place: full loudness would be too much for it.
    _tone(tmp_path / "a.wav", [(4, 700), (0.01, 20000), (4, 700)])
    music.same_loudness(tmp_path / "a.wav", tmp_path / "out.wav")
    with wave.open(str(tmp_path / "out.wav")) as w:
        assert max(recordings.samples(w.readframes(w.getnframes()))) < 32767


def test_silent_track_is_refused(tmp_path):
    _tone(tmp_path / "a.wav", [(1, 0)])
    with pytest.raises(AppError) as exc:
        music.same_loudness(tmp_path / "a.wav", tmp_path / "out.wav")
    assert exc.value.code == "music.silent"


@needs_ffmpeg
def test_convert_makes_one_phone_file(tmp_path):
    (tmp_path / "up").write_bytes(tone_wav(2))
    name, duration, size = asyncio.run(music.convert(tmp_path / "up", "wav", tmp_path))
    path = music.file_path(tmp_path, name)
    assert duration == 2000 and path.stat().st_size == size
    with wave.open(str(path)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (8000, 1, 2)
    assert [p.name for p in music.folder(tmp_path).iterdir()] == [path.name]


@needs_ffmpeg
def test_too_long_track(tmp_path, monkeypatch):
    monkeypatch.setattr(music, "MAX_SECONDS", 1)
    (tmp_path / "up").write_bytes(tone_wav(3))
    with pytest.raises(AppError) as exc:
        asyncio.run(music.convert(tmp_path / "up", "wav", tmp_path))
    assert exc.value.code == "music.too_long"
    assert list(music.folder(tmp_path).iterdir()) == []


def test_files_stay_a_day_after_their_track_was_removed(tmp_path):
    folder = music.folder(tmp_path)
    folder.mkdir()
    for name in (A, B):
        (folder / f"{name}.wav").write_bytes(b"x")
        os.utime(folder / f"{name}.wav", (1, 1))  # uploaded long ago
    (folder / "notes.wav").write_bytes(b"x")
    music.release_files(tmp_path, [B, C])  # C has no file any more
    removed_at = (folder / f"{B}.wav").stat().st_mtime
    assert music.cleanup(tmp_path, {A}, now=removed_at + 23 * 3600) == 0
    assert music.cleanup(tmp_path, {A}, now=removed_at + 25 * 3600) == 1
    assert sorted(p.stem for p in folder.iterdir()) == [A, "notes"]


def test_cleanup_without_a_folder(tmp_path):
    assert music.cleanup(tmp_path, set()) == 0


@pytest.mark.parametrize("name", ["../x", "a" * 31, A + "\n", A.upper()])
def test_file_names_cannot_leave_the_folder(tmp_path, name):
    with pytest.raises(ValueError):
        music.file_path(tmp_path, name)


@pytest.mark.parametrize(
    ("filename", "label"),
    [
        ("Morning song.mp3", "Morning song"),
        ("C:\\music\\a;b.wav", "a b"),
        ("../../etc/x.ogg", "x"),
        ("موسیقی آرام.mp3", "موسیقی آرام"),
        ("", "-"),
        ("x" * 90 + ".wav", "x" * 64),
    ],
)
def test_track_label(filename, label):
    assert music.track_label(filename) == label


def _music(shuffle, files):
    tracks = [MusicTrack(file=f, position=i) for i, f in enumerate(files)]
    return Music(id=7, name="x", shuffle=shuffle, tracks=tracks)


def test_play_order():
    files = [c * 32 for c in "0123456789"]
    assert music.play_order(_music(False, files)) == files
    mixed = music.play_order(_music(True, files))
    assert sorted(mixed) == files and mixed != files
    assert music.play_order(_music(True, files)) == mixed  # the same at every apply
    # Also when the mixed order happens to be the one of the list.
    assert music.play_order(_music(True, mixed)) != mixed


EXT = RenderedExtension("1010", "Desk", "Passw0rd-1234567890")
TRUNK = RenderedTrunk("prov", "ip", "192.0.2.1", 5060, "1", None, None, None, None, "alaw")


def _queue(number, music_id=None):
    hangup = RenderedDest("hangup")
    return RenderedQueue(number, ("1010",), "ringall", 20, 300, 0, 0, True, "off", hangup, music_id)


def test_render_music():
    library = [RenderedMusic(12, (C, A), any_start=True), RenderedMusic(3, (B,))]
    out = render(
        [EXT], [TRUNK], queues=[_queue("2200", 12), _queue("2201")], music=library, hold_music=3
    )
    path = "entry = /var/lib/asterisk/sounds/rpbx/music/"
    assert out[MUSIC_FILE].split("\n\n", 1)[1] == (
        f"[rpbx-music-3]\nmode = playlist\n{path}{B}\n\n"
        "[rpbx-music-12]\nmode = playlist\n"
        "; The tracks are in a mixed order already; callers begin at different ones.\n"
        f"sort = randstart\n{path}{C}\n{path}{A}\n"
    )
    first, second = out[QUEUES_FILE].split("[rpbx-2201]")
    assert "musicclass = rpbx-music-12\n" in first and "musicclass = default\n" in second
    # Hold on a phone, and hold on the other side of a trunk.
    assert out[PJSIP_FILE].count("moh_suggest = rpbx-music-3\n") == 2


def test_render_without_music_changes_nothing():
    out = render([EXT], [TRUNK], queues=[_queue("2200")])
    assert "[" not in out[MUSIC_FILE]
    assert "moh_suggest" not in out[PJSIP_FILE]
    assert "musicclass = default\n" in out[QUEUES_FILE]


def test_render_refuses_broken_music():
    with pytest.raises(ValueError):
        render([EXT], queues=[_queue("2200", 5)])
    with pytest.raises(ValueError):
        render([EXT], hold_music=5)
    for bad in ((0, (A,)), (1, ()), (1, ("../x",)), (1, (A + "\nmode = custom",))):
        with pytest.raises(ValueError):
            RenderedMusic(*bad)

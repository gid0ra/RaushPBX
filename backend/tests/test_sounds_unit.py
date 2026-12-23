"""Sound library: format detection, names, conversion with ffmpeg (skipped without it)."""

import asyncio
import io
import math
import os
import shutil
import struct
import wave
from pathlib import Path

import pytest

from rpbx import sounds
from rpbx.errors import AppError

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def tone_wav(seconds: float, rate: int = 44100, channels: int = 2) -> bytes:
    """A 440 Hz tone as a WAV file."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(seconds * rate)):
            v = int(8000 * math.sin(2 * math.pi * 440 * i / rate))
            frames += struct.pack("<h", v) * channels
        w.writeframes(bytes(frames))
    return buf.getvalue()


@pytest.mark.parametrize(
    ("head", "fmt"),
    [
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"),
        (b"OggS\x00\x02", "ogg"),
        (b"fLaC\x00\x00", "flac"),
        (b"\x00\x00\x00\x20ftypM4A ", "mov"),
        (b"ID3\x04\x00", "mp3"),
        (b"\xff\xfb\x90\x00", "mp3"),
    ],
)
def test_detect_format(head, fmt):
    assert sounds.detect_format(head) == fmt


@pytest.mark.parametrize(
    "head", [b"", b"<html>", b"#EXTM3U\n", b"\x89PNG\r\n\x1a\n", b"RIFF\x00\x00\x00\x00AVI "]
)
def test_detect_format_refuses_other_files(head):
    with pytest.raises(AppError) as exc:
        sounds.detect_format(head)
    assert exc.value.code == "sound.unsupported_format"


def test_label():
    assert sounds.validate_label("  Main   greeting ") == "Main greeting"
    assert sounds.validate_label("پیام خوشامد") == "پیام خوشامد"
    for bad in ("", "   ", "a;b", 'a"b', "x" * 65, "a\x00b"):
        with pytest.raises(AppError):
            sounds.validate_label(bad)


def test_names():
    assert sounds.asterisk_name(12) == "rpbx/sound-12"
    assert sounds.file_paths(Path("/s"), 12) == (Path("/s/sound-12.wav"), Path("/s/sound-12.wav16"))


@needs_ffmpeg
def test_convert_wav(tmp_path):
    src = tmp_path / "in.wav"
    src.write_bytes(tone_wav(1.5))
    out = tmp_path / "out"
    out.mkdir()
    duration = asyncio.run(sounds.convert(src, "wav", out, 3))
    assert 1450 <= duration <= 1550
    a, b = sounds.file_paths(out, 3)
    with wave.open(str(a)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (8000, 1, 2)
    with wave.open(str(b)) as w:
        assert (w.getframerate(), w.getnchannels()) == (16000, 1)
    if os.name == "posix":
        assert a.stat().st_mode & 0o777 == sounds.FILE_MODE
    # Nothing else is left in the directory.
    assert sorted(p.name for p in out.iterdir()) == ["sound-3.wav", "sound-3.wav16"]


@needs_ffmpeg
def test_convert_refuses_too_long(tmp_path, monkeypatch):
    monkeypatch.setattr(sounds, "MAX_SECONDS", 1)
    src = tmp_path / "in.wav"
    src.write_bytes(tone_wav(3, rate=8000, channels=1))
    with pytest.raises(AppError) as exc:
        asyncio.run(sounds.convert(src, "wav", tmp_path, 1))
    assert exc.value.code == "sound.too_long"
    assert not sounds.file_paths(tmp_path, 1)[0].exists()


@needs_ffmpeg
@pytest.mark.parametrize("data", [b"RIFF\x00\x00\x00\x00WAVEjunkjunk", b"ID3" + b"\x00" * 200])
def test_convert_refuses_broken_files(tmp_path, data):
    src = tmp_path / "in.bin"
    src.write_bytes(data)
    with pytest.raises(AppError) as exc:
        asyncio.run(sounds.convert(src, sounds.detect_format(data), tmp_path, 1))
    assert exc.value.code == "sound.invalid_file"


def test_convert_without_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(AppError) as exc:
        asyncio.run(sounds.convert(tmp_path / "x", "wav", tmp_path, 1))
    assert exc.value.code == "sound.converter_missing"

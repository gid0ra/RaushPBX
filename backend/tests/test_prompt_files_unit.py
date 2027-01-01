"""The list of prompts, the admin's own files and the preparation of recordings. All made up."""

import asyncio
import math
import os
import random
import re
import shutil
import subprocess
from array import array
from pathlib import Path

import pytest

from rpbx import prompt_files, recordings, sounds, voices
from rpbx.errors import AppError
from rpbx.models import AppSetting  # noqa: F401  (registers the models)

from .test_sounds_unit import needs_ffmpeg, tone_wav
from .test_voices_unit import REAL, package, wav

NAME = "pbx-invalid"


def tone(ms: int, level: float = 0.1) -> list[int]:
    return [round(32767 * level * math.sin(i / 3)) for i in range(ms * 8)]


def recording(*parts: list[int]) -> array:
    return array("h", [x for part in parts for x in part])


def quiet(ms: int) -> list[int]:
    return [0] * (ms * 8)


# ---------------------------------------------------------------------- the list
def test_numbers_never_change_their_meaning():
    table = prompt_files.table()
    assert [p.no for p in table] == list(range(1, len(table) + 1))
    assert len({p.name for p in table}) == len(table)
    fixed = {1: "rpbx-busy", 83: "digits/0", 253: "rpbx-queue-all-busy", 294: "digits/h-30", 295: "rpbx-offline",
             296: "rpbx-no-answer"}  # fmt: skip
    assert {no: table[no - 1].name for no in fixed} == fixed


def test_every_prompt_of_the_packages_is_in_the_list():
    listed = {p.name for p in prompt_files.listed("fa")}
    for description in REAL.glob("*/voice.json"):
        voice = voices.read_package(description.parent)
        # A short silence in Persian: there is nothing to say.
        assert voice.files - listed == {"vm-message", "vm-messages"}
        assert listed <= voice.files


def test_the_prompts_of_the_dialplan_are_in_the_list():
    root = Path(__file__).parents[2]
    dialplan = (root / "asterisk/config/extensions.conf").read_text(encoding="utf-8")
    template = root / "backend/src/rpbx/asterisk/templates/extensions_rpbx.conf.j2"
    dialplan += template.read_text(encoding="utf-8")
    played = set(re.findall(r"(?:Playback|Background)\(([a-z][\w/-]*)[,)]", dialplan))
    assert "pbx-invalid" in played
    names = {p.name for p in prompt_files.table()}
    assert played - names <= {"beep", "beeperr"}  # tones


# ---------------------------------------------------------------------- own files
def put(sounds: Path, voice: str, name: str, value: int) -> None:
    sounds.mkdir(exist_ok=True)
    new = sounds / f"new-{value}.wav"
    new.write_bytes(wav(value))
    prompt_files.replace(sounds, voice, name, new)


def used(sounds: Path, voice: str = "v", version: str = "current") -> bytes | None:
    path = prompt_files.own_files(sounds, voice, version).get(NAME)
    return path.read_bytes() if path else None


def test_replace_and_go_back(tmp_path):
    folder = tmp_path / "sounds"
    put(folder, "v", NAME, 1)
    assert (used(folder), used(folder, version="previous")) == (wav(1), None)
    prompt_files.swap(folder, "v", NAME)  # the version before was the default
    assert (used(folder), used(folder, version="previous")) == (None, wav(1))
    prompt_files.swap(folder, "v", NAME)
    put(folder, "v", NAME, 2)
    assert (used(folder), used(folder, version="previous")) == (wav(2), wav(1))
    prompt_files.swap(folder, "v", NAME)
    assert (used(folder), used(folder, version="previous")) == (wav(1), wav(2))
    assert prompt_files.use_default(folder, "v", NAME)
    assert (used(folder), used(folder, version="previous")) == (None, wav(1))
    assert not prompt_files.use_default(folder, "v", NAME)
    with pytest.raises(AppError):
        prompt_files.swap(folder, "v", "vm-goodbye")
    assert not list(folder.rglob(".new-*"))


def test_a_sound_waits_until_it_is_confirmed(tmp_path):
    token, folder = prompt_files.expect(tmp_path, "v", NAME, None)
    assert prompt_files.arrived(tmp_path, token) is None
    sound = recording(quiet(500), tone(400), quiet(500))
    prompt_files.write_wav(folder / "before.wav", recordings.to_pcm(sound))
    waiting = prompt_files.fill_pending(tmp_path, token)
    assert prompt_files.arrived(tmp_path, token) == waiting
    assert waiting.before.duration_ms == 1400 and waiting.after.duration_ms == 500
    assert prompt_files.own_files(tmp_path, "v") == {}
    assert prompt_files.confirm(tmp_path, token, prepared=True) == ("v", NAME)
    assert len(used(tmp_path)) == 500 * 16 + 44
    for gone in (token, "0" * 32, "../../etc", ""):
        with pytest.raises(AppError) as exc:
            prompt_files.pending(tmp_path, gone)
        assert exc.value.code == "prompts.pending_gone"


def test_an_expected_sound_that_cannot_be_used(tmp_path):
    token, _ = prompt_files.expect(tmp_path, "v", NAME, None)
    prompt_files.fail_pending(tmp_path, token, "prompts.too_long")
    assert prompt_files.arrived(tmp_path, token) == "prompts.too_long"
    with pytest.raises(AppError):
        prompt_files.confirm(tmp_path, token, prepared=True)
    prompt_files.cancel(tmp_path, token)
    prompt_files.fail_pending(tmp_path, token, "x")  # cancelled meanwhile: nothing comes back
    with pytest.raises(AppError):
        prompt_files.arrived(tmp_path, token)


def test_sounds_nobody_confirms_are_removed(tmp_path):
    old, folder = prompt_files.new_pending(tmp_path)
    os.utime(folder, (1, 1))
    new, _ = prompt_files.new_pending(tmp_path)
    left = [p.name for p in (tmp_path / "prompts" / ".pending").iterdir()]
    assert left == [new] and old != new


# ---------------------------------------------------------------------- what callers hear
def test_an_own_sentence_is_used_at_once_a_piece_waits(tmp_path):
    root = tmp_path / "packages"
    package(root, "test-one", 1000)
    installed = voices.installed(str(root))
    voice = voices.find(installed, "test-one")
    pieces = [n for n in voice.files if voices.is_piece(n)]
    own = {}
    for name in ["pbx-invalid", *pieces]:
        own[name] = tmp_path / f"{name.replace('/', '_')}.wav"
        own[name].write_bytes(wav(7))
    last = pieces[-1]
    some = {k: v for k, v in own.items() if k != last}
    plan = voices.assemble(voice, installed, some)
    assert plan["pbx-invalid"] == own["pbx-invalid"]
    assert plan["queue-youarenext"] == voice.path("queue-youarenext")
    assert {plan[n] for n in pieces} == {voice.path(n) for n in pieces}
    everything = voices.assemble(voice, installed, own)
    assert {everything[n] for n in pieces} == {own[n] for n in pieces}


def test_english_with_own_prompts(tmp_path):
    names = [p.name for p in prompt_files.listed("en")]
    own = {"pbx-invalid": tmp_path / "a.wav", "digits/3": tmp_path / "b.wav"}
    for path in own.values():
        path.write_bytes(wav(5))
    english = voices.english_with(own, tmp_path / "own")
    assert english.channel_language == "rpbx/voices/en_own"
    voices.publish(english, (), tmp_path, own, names)
    folder = tmp_path / "voices" / "en_own"
    # A single number would be another voice in the middle of a sentence: Asterisk's stays.
    assert [p.name for p in folder.rglob("*.wav")] == ["pbx-invalid.wav"]


# ---------------------------------------------------------------------- preparing a recording
@pytest.mark.parametrize("level", [0.004, 0.05, 0.5])
@pytest.mark.parametrize("ms", [150, 400, 3000])
def test_same_loudness_and_short_ends(level, ms):
    out = recordings.prepare(recording(quiet(700), tone(ms, level), quiet(900)))
    report = recordings.examine(out)
    assert report.level_db == pytest.approx(recordings.TARGET_DB, abs=0.7)
    assert report.problems == ()
    assert ms + 90 <= report.duration_ms <= ms + 130
    assert max(abs(x) for x in out) < 32767


def test_a_pause_inside_stays():
    out = recordings.prepare(recording(quiet(300), tone(500), quiet(800), tone(500), quiet(300)))
    assert recordings.spoken_ms(out) == pytest.approx(1800, abs=20)


def test_what_looks_wrong_is_reported():
    noise = random.Random(1)  # noqa: S311
    hiss = [noise.randrange(-900, 900) for _ in range(300 * 8)]
    loud = [max(min(x, 32767), -32768) for x in tone(500, 3.0)]
    problems = {
        "silent": recording(quiet(1000)),
        "quiet": recording(quiet(200), tone(500, 0.004), quiet(200)),
        "distorted": recording(quiet(200), loud, quiet(200)),
        "noisy": recording(hiss, tone(500, 0.2), hiss),
        "cut_off": recording(tone(500), quiet(200)),
    }
    for problem, sound in problems.items():
        assert problem in recordings.examine(sound).problems, problem
    good = recording(quiet(200), tone(1000), quiet(200))
    assert recordings.examine(good).problems == ()
    assert recordings.examine(good, usual_ms=300).problems == ("long",)
    assert recordings.examine(good, usual_ms=4000).problems == ("short",)
    assert recordings.prepare(problems["silent"]) == problems["silent"]


# ---------------------------------------------------------------------- formats
@pytest.mark.parametrize(
    ("head", "name", "expected"),
    [
        (b"\xff" * 16, "a.ulaw", "mulaw"),
        (b"\xd5" * 16, "A.ALAW", "alaw"),
        (b"\xd0" * 16, "a.gsm", "gsm"),
        (b"\x12" * 16, "a.g722", "g722"),
        (b"RIFF\0\0\0\0WAVEfmt ", "a.ulaw", "wav"),
        (b"ID3" + bytes(13), "a.mp3", "mp3"),
    ],
)
def test_formats_without_a_header_by_name(head, name, expected):
    assert sounds.detect_named(head, name) == expected


def test_other_files_are_refused():
    for name in ("a.txt", "a", "ulaw", "a.ulaw.exe", ""):
        with pytest.raises(AppError):
            sounds.detect_named(b"#EXTM3U\nhttp://x", name)


@needs_ffmpeg
@pytest.mark.parametrize("ending", ["wav", "ulaw", "alaw", "gsm", "g722", "mp3"])
def test_each_format_becomes_a_phone_file(tmp_path, ending):
    source, made, out = tmp_path / "s.wav", tmp_path / f"s.{ending}", tmp_path / "out.wav"
    source.write_bytes(tone_wav(1.0))
    if ending != "wav":
        codec = {"ulaw": "mulaw", "alaw": "alaw"}.get(ending, ending)
        rate = "16000" if ending == "g722" else "8000"
        done = subprocess.run(  # noqa: S603
            [shutil.which("ffmpeg"), "-loglevel", "error", "-i", source, "-ar", rate, "-ac", "1",
             "-f", codec, made], capture_output=True, text=True,
        )  # fmt: skip
        if done.returncode and ending == "gsm":
            pytest.skip("this ffmpeg cannot write GSM")
        assert done.returncode == 0, done.stderr
    fmt = sounds.detect_named(made.read_bytes()[:16], made.name)
    length = asyncio.run(sounds.to_phone_wav(made, fmt, out, 60, "prompts.too_long"))
    assert length == pytest.approx(1000, abs=80)
    assert prompt_files.read_wav(out)

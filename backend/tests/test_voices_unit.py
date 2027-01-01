"""Voices of the system prompts, with made-up packages: no real audio is in Git."""

import hashlib
import io
import json
import wave
import zipfile
from pathlib import Path

import pytest

from rpbx import voices

REAL = Path(__file__).parents[1] / "voices"
RULES = "[base]\n_[n]um:X => digits/${SAY}\n[queue]\n_[n]um:X => digits/${SAY}-th\n"
SENTENCES = ["queue-youarenext", "pbx-invalid"]
PIECES = ["queue-thereare", "queue-callswaiting", "digits/3", "digits/3-th"]


def wav(value: int, rate: int = 8000) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(value.to_bytes(2, "little", signed=True) * 80)
    return out.getvalue()


def package(root: Path, voice_id: str, value: int = 1000, *, audio: bool = True, **changes) -> Path:
    """A voice in a made-up language: every sample of its audio is ``value``."""
    (root / "rules").mkdir(parents=True, exist_ok=True)
    for name in ("en", "xx"):
        (root / "rules" / f"{name}.conf").write_text(RULES, encoding="utf-8")
    folder = root / voice_id
    folder.mkdir()
    data = {
        "id": voice_id, "language": "xx", "code": voice_id.split("-")[-1],
        "names": {"en": f"Voice {voice_id}"}, "gender": None, "preselected": False,
        "archive_sha256": "0" * 64, "rules": "xx", "sample": ["queue-thereare", "digits/3"],
        "files": SENTENCES + PIECES,
    } | changes  # fmt: skip
    (folder / "voice.json").write_text(json.dumps(data), encoding="utf-8")
    if audio:
        for name in data["files"]:
            path = folder / "sounds" / f"{name}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(wav(value))
    return folder


@pytest.fixture
def three(tmp_path):
    root = tmp_path / "packages"
    for number, name in enumerate(("test-one", "test-two", "test-three"), 1):
        package(root, name, number * 1000)
    return root


def test_the_packages_in_git_make_sense():
    found = [voices.read_package(p.parent) for p in sorted(REAL.glob("*/voice.json"))]
    assert [v.id for v in found] == ["piper-fa-female-v1", "piper-fa-male-v1"]
    assert [v.preselected for v in found] == [False, True]
    assert {v.channel_language for v in found} == {
        "rpbx/voices/fa_female", "rpbx/voices/fa_male"
    }  # fmt: skip
    # Their audio is not in Git: nothing can be chosen but English.
    assert voices.installed(str(REAL)) == (voices.ENGLISH_VOICE,)
    assert voices.read_rules(REAL / "rules" / "en.conf").base


def test_a_new_package_needs_no_change_in_the_code(three):
    found = voices.installed(str(three))
    assert [v.id for v in found] == ["asterisk-en", "test-one", "test-three", "test-two"]
    assert voices.find(found, "test-three").language == "xx"


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "other"},
        {"language": "../x"},
        {"code": "a_b"},
        {"code": "../../etc"},
        {"names": {"fa": "x"}},
        {"names": "x"},
        {"files": ["../../secret", "digits/3", "queue-thereare"]},
        {"files": []},
        {"sample": ["not-there"]},
        {"rules": "../xx"},
    ],
)
def test_a_wrong_package_is_left_out(tmp_path, changes):
    package(tmp_path, "test-bad", audio=False, **changes)
    (tmp_path / "test-bad" / "sounds").mkdir()
    package(tmp_path, "test-good")
    assert [v.id for v in voices.installed(str(tmp_path))] == ["asterisk-en", "test-good"]


def test_two_packages_for_one_folder(tmp_path):
    package(tmp_path, "a-same")
    package(tmp_path, "b-same")
    assert [v.id for v in voices.installed(str(tmp_path))] == ["asterisk-en", "a-same"]


@pytest.mark.parametrize("missing", SENTENCES + PIECES)
def test_no_sentence_has_two_voices(three, tmp_path, missing):
    found = voices.installed(str(three))
    one = voices.find(found, "test-one")
    one.path(missing).unlink()
    plan = voices.assemble(one, found)
    assert plan.keys() == one.files
    source = {name: path.relative_to(three).parts[0] for name, path in plan.items()}
    together = {source[name] for name in PIECES}
    assert len(together) == 1  # all numbers and what is said around them
    assert source[missing] != "test-one"
    assert {source[n] for n in SENTENCES if n != missing} == {"test-one"}


@pytest.mark.parametrize("missing", ["pbx-invalid", "digits/3"])
def test_english_when_no_voice_of_the_language_has_it(three, missing):
    found = voices.installed(str(three))
    for voice in found[1:]:
        voice.path(missing).unlink()
    plan = voices.assemble(found[1], found)
    left_out = PIECES if missing in PIECES else [missing]
    assert plan.keys() == found[1].files - set(left_out)


def test_publish(three, tmp_path):
    found = voices.installed(str(three))
    one, sounds = found[1], tmp_path / "sounds"
    sounds.mkdir()
    assert voices.publish(one, found, sounds) is True
    folder = sounds / "voices" / "xx_one"
    assert {p.relative_to(folder).as_posix() for p in folder.rglob("*.wav")} == {
        f"{n}.wav" for n in one.files
    }
    before = (folder / "pbx-invalid.wav").stat().st_mtime_ns
    assert voices.publish(one, found, sounds) is True
    assert (folder / "pbx-invalid.wav").stat().st_mtime_ns == before  # nothing written again
    # A file that got lost comes back; one that does not belong there goes.
    (folder / "pbx-invalid.wav").unlink()
    (folder / "digits" / "9.wav").write_bytes(b"x")
    voices.publish(one, found, sounds)
    assert (folder / "pbx-invalid.wav").is_file() and not (folder / "digits" / "9.wav").exists()
    # Without numbers its rules must not be used.
    for voice in found[1:]:
        voice.path("digits/3").unlink()
    assert voices.publish(one, found, sounds) is False
    assert not (folder / "digits" / "3-th.wav").exists()


def test_say_rules(three):
    found = voices.installed(str(three))
    english = voices.read_rules(three / "rules" / "en.conf")
    say = voices.say_rules(found[1:], {"test-two"}, english)
    assert [name for name, _ in say.sections] == [
        "en", "rpbx/voices/xx_two", "rpbx/voices/xx_two_queue",
        "rpbx/voices/xx_two_first",
    ]  # fmt: skip
    # The first rule that fits is used: the position in a queue before the plain number.
    assert say.sections[2][1][0].endswith("-th")
    assert voices.say_rules(found[1:], set(), english).sections == ()


def test_rules_accept_only_rules(tmp_path):
    path = tmp_path / "xx.conf"
    for text in ("", "[base]\n#exec rm\n", "[general]\nmode = old\n", "_[n]um:X => digits/1\n"):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            voices.read_rules(path)


def test_sample(three, tmp_path):
    found = voices.installed(str(three))
    with wave.open(io.BytesIO(voices.sample(found[1], ""))) as w:
        assert (w.getframerate(), w.getnframes()) == (8000, 160)
        value = int.from_bytes(w.readframes(1), "little", signed=True)
    assert abs(value - 1000) < 40  # through G.711, as on the phone
    assert voices.sample(voices.ENGLISH_VOICE, str(tmp_path)) is None
    (tmp_path / "samples").mkdir()
    (tmp_path / "samples" / "en.ulaw").write_bytes(b"\xff" * 80)
    with wave.open(io.BytesIO(voices.sample(voices.ENGLISH_VOICE, str(tmp_path)))) as w:
        assert w.readframes(80) == b"\0" * 160


def test_unpack(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    folder = package(source, "test-zip", audio=False)
    package(source, "test-none", audio=False)
    archive = source / "test-zip.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name in SENTENCES + PIECES:
            z.writestr(f"test-zip/sounds/{name}.wav", wav(1))
        z.writestr("test-zip/licenses/VOICE.txt", "licence")
        z.writestr("../outside.txt", "x")
        z.writestr("test-zip/other.sh", "x")
    with pytest.raises(ValueError, match="checksum"):
        voices.unpack(source, target)
    description = json.loads((folder / "voice.json").read_text(encoding="utf-8"))
    description["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    (folder / "voice.json").write_text(json.dumps(description), encoding="utf-8")
    assert voices.unpack(source, target) == ["test-zip"]
    assert (target / "test-zip" / "licenses" / "VOICE.txt").read_text() == "licence"
    assert not (tmp_path / "outside.txt").exists() and not list(target.rglob("other.sh"))
    assert [v.id for v in voices.installed(str(target))] == ["asterisk-en", "test-zip"]


def test_sentences_a_caller_does_not_hear(tmp_path):
    root = tmp_path / "packages"
    package(root, "test-one", files=["rpbx-busy", "rpbx-offline", "digits/3"], sample=["digits/3"])
    (root / "test-one/sounds/rpbx-offline.wav").unlink()
    package(root, "test-two", files=["rpbx-no-answer", "digits/3"], sample=["digits/3"])
    package(root, "test-three", files=["rpbx-offline"], sample=["rpbx-offline"], language="yy")
    found = voices.installed(str(root))
    one = voices.find(found, "test-one")
    names = ("rpbx-busy", "rpbx-no-answer", "rpbx-offline")
    missing = voices.silent(one, found, (), names)
    assert missing == ["rpbx-no-answer", "rpbx-offline"]
    # The same answer as the folder Asterisk gets.
    assert missing == [n for n in names if n not in voices.assemble(one, found)]
    assert voices.silent(one, found, {"rpbx-offline"}, names) == ["rpbx-no-answer"]
    assert voices.silent(voices.ENGLISH_VOICE, found, (), names) == []

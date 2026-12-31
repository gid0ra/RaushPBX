"""ZIP files with prompts: names, and files made to do harm. All sounds are artificial."""

import stat
import struct
import zipfile

import pytest

from rpbx import prompt_files, prompt_zip
from rpbx.errors import AppError

FA = prompt_files.listed("fa")
ROW = {p.no: p.name for p in FA}


def make(tmp_path, files, compression=zipfile.ZIP_DEFLATED):
    path = tmp_path / "set.zip"
    with zipfile.ZipFile(path, "w", compression) as z:
        for name, data in files.items() if isinstance(files, dict) else files:
            z.writestr(name, data)
    return path


def matched(path, language="fa"):
    with prompt_zip.open_zip(path) as z:
        return prompt_zip.match(z, language, prompt_files.listed(language))


def refused(path):
    with pytest.raises(AppError) as e, prompt_zip.open_zip(path) as z:
        unpack = prompt_zip.Unpacker(z)
        for info in z.infolist():
            unpack.read(info)
    return e.value.code


def test_a_set_of_another_system(tmp_path):
    files = {
        "sounds/pr/vm-goodbye.wav": b"a",
        "sounds/pr/vm-goodbye.gsm": b"a",  # the same prompt in a second format
        "sounds/pr/digits/3.wav": b"a",
        "sounds/pr/VM-inbox.wav": b"a",
        "sounds/pr/pbx-invalid.gsm.wav": b"a",
        "sounds/pr/check-number-dial-again.gsm.wav": b"a",
        "sounds/pr/something.pk": b"a",
        "sounds/pr/say.conf": b"a",
        "sounds/en/vm-review.wav": b"a",
        "__MACOSX/pr/._vm-goodbye.wav": b"a",
    }
    got = matched(make(tmp_path, files))
    assert {n: f.info.filename for n, f in got.known.items()} == {
        "vm-goodbye": "sounds/pr/vm-goodbye.wav",
        "digits/3": "sounds/pr/digits/3.wav",
        "vm-INBOX": "sounds/pr/VM-inbox.wav",
        "pbx-invalid": "sounds/pr/pbx-invalid.gsm.wav",
    }
    assert got.known["pbx-invalid"].doubled
    assert got.unknown == [
        "sounds/pr/check-number-dial-again.gsm.wav", "sounds/en/vm-review.wav"
    ]  # fmt: skip
    assert (got.ignored, got.twice) == (3, [])


def test_rows_of_the_recording_sheet(tmp_path):
    got = matched(make(tmp_path, {f"{no:03}.wav": b"a" for no in ROW}))
    assert {n: f.info.filename for n, f in got.known.items()} == {
        name: f"{no:03}.wav" for no, name in ROW.items()
    }
    assert matched(make(tmp_path, {"999.wav": b"a", "3.wav": b"a"})).known == {}


def test_the_right_name_wins_and_two_equal_ones_do_not(tmp_path):
    files = {"vm-goodbye.gsm.wav": b"a", "vm-goodbye.gsm": b"b", "a/pbx-invalid.wav": b"a",
             "b/pbx-invalid.wav": b"b"}  # fmt: skip
    got = matched(make(tmp_path, files))
    assert got.known["vm-goodbye"].ending == "gsm" and not got.known["vm-goodbye"].doubled
    assert got.twice == ["pbx-invalid"] and "pbx-invalid" not in got.known


@pytest.mark.parametrize(
    "name", ["../vm-goodbye.wav", "a/../../b.wav", "/etc/a.wav", "C:/a.wav", "a\\b.wav", "in.zip"]
)
def test_names_that_are_refused(tmp_path, name):
    info = zipfile.ZipInfo("x")
    info.filename = info.orig_filename = name
    assert refused(make(tmp_path, [(info, b"a")])) == "prompts.zip_refused"


def test_links_and_passwords_are_refused(tmp_path):
    link = zipfile.ZipInfo("vm-goodbye.wav")
    link.create_system, link.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
    assert refused(make(tmp_path, [(link, b"/etc/passwd")])) == "prompts.zip_refused"
    path = make(tmp_path, {"vm-goodbye.wav": b"a"})
    data = bytearray(path.read_bytes())
    data[data.index(b"PK\x01\x02") + 8] |= 1
    path.write_bytes(data)
    assert refused(path) == "prompts.zip_refused"


def test_not_a_zip_file(tmp_path):
    path = tmp_path / "a.zip"
    for data in (b"", b"PK", b"RIFF" * 100, b"PK\x05\x06", b"PK\x05\x06" + b"\xff" * 18):
        path.write_bytes(data)
        assert refused(path) == "prompts.zip_refused"


def test_too_many_files(tmp_path, monkeypatch):
    monkeypatch.setattr(prompt_zip, "MAX_FILES", 5)
    path = make(tmp_path, {f"{i}.wav": b"" for i in range(6)})
    assert refused(path) == "prompts.zip_refused"
    # A count that is too small does not help: the list itself is counted again.
    data = bytearray(path.read_bytes())
    data[-14:-10] = struct.pack("<HH", 1, 1)
    path.write_bytes(data)
    assert refused(path) == "prompts.zip_refused"


def test_zip_bomb(tmp_path):
    big = bytes(9 * 1024 * 1024)
    path = make(tmp_path, {f"{i}.wav": big for i in range(4)})
    assert path.stat().st_size < 100_000
    assert refused(path) == "prompts.zip_refused"


def test_wrong_sizes_and_damaged_files(tmp_path, monkeypatch):
    monkeypatch.setattr(prompt_zip, "MAX_FILE_BYTES", 1000)
    path = make(tmp_path, {"a.wav": bytes(2000), "b.wav": bytes(500), "c.wav": b"abc" * 9})
    data = path.read_bytes()
    # The header says that a.wav is small.
    path.write_bytes(data.replace(struct.pack("<L", 2000), struct.pack("<L", 10)))
    with prompt_zip.open_zip(path) as z:
        unpack = prompt_zip.Unpacker(z)
        a, b, c = z.infolist()
        assert unpack.read(a) is None
        assert unpack.read(b) == bytes(500)
        c.CRC ^= 1
        assert unpack.read(c) is None


def test_the_limit_for_the_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(prompt_zip, "MAX_ZIP_BYTES", 10)
    with pytest.raises(AppError) as e:
        prompt_zip.open_zip(make(tmp_path, {"a.wav": b""}))
    assert e.value.code == "prompts.zip_too_large"

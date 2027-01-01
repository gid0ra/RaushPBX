"""From the files of Asterisk to the parts of one call, without a database."""

import os
import shutil
import time

import pytest

from rpbx.call_recordings import Folders, group, parse, plan, take

T = 1_798_811_157_000  # ms
A, B, B2, D = "1798811157.0", "1798811157.1", "1798811160.2", "1798811160.3"


def write(folder, ms, linked, own, other, who, seconds=1.0, kind="sln16"):
    path = folder / f"{ms}_{linked}_{own}_{other}_{who}.{kind}"
    path.write_bytes(b"" if kind == "never" else b"\0" * int(seconds * 32_000))
    return path


def parts(folder):
    return [parse(p) for p in sorted(folder.iterdir())]


def transfer(folder):
    """1001 calls 1002, who asks 1003 and hands the call over."""
    write(folder, T, A, A, B, "1001", 5)
    write(folder, T, A, B, A, "1002", 5)
    write(folder, T + 3000, B2, B2, D, "1002", 2)
    write(folder, T + 3000, B2, D, B2, "1003", 2)
    write(folder, T + 5040, A, A, D, "1001", 4)
    write(folder, T + 5040, B2, D, A, "1003", 4)


def test_a_transferred_call_is_one_recording(tmp_path):
    transfer(tmp_path)
    write(tmp_path, T, "1798811157.8", "1798811157.8", "1798811157.9", "1005")
    calls = group(parts(tmp_path))
    assert sorted(len(c) for c in calls) == [1, 6]
    todo = plan(max(calls, key=len))
    assert (todo.start, todo.duration, todo.cut) == (T, 9040, False)
    assert todo.ids == [A, B, B2, D]
    assert todo.folder == f"202701/{A}-{T}"
    assert todo.parts == [
        {"at": 0, "ms": 5000, "who": ["1001", "1002"]},
        {"at": 3000, "ms": 2000, "who": ["1002", "1003"]},
        {"at": 5040, "ms": 4000, "who": ["1001", "1003"]},
    ]
    assert [(who, len(files)) for who, files in todo.sides] == [
        ("1001", 2), ("1002", 1), ("1002", 1), ("1003", 2),
    ]  # fmt: skip


def test_silence_says_why(tmp_path):
    write(tmp_path, T, A, A, B, "1002", kind="never")
    (call,) = group(parts(tmp_path))
    todo = plan(call)
    assert (todo.parts, todo.sides, todo.duration) == ([{"at": 0, "never": "1002"}], [], 0)
    write(tmp_path, T + 2000, A, A, D, "1001", 1)
    (call,) = group(parts(tmp_path))
    assert plan(call).parts[1] == {"at": 2000, "ms": 1000, "who": ["1001"]}


def test_nothing_to_keep(tmp_path):
    write(tmp_path, T, A, A, B, "1001", 0)
    (call,) = group(parts(tmp_path))
    assert plan(call) is None


@pytest.mark.parametrize(
    "name",
    ["x.sln16", f"{T}_{A}_{A}_{B}_10 01.sln16", f"{T}_{A}_{A}_{B}_1001.wav", "..",
     f"{T}_{A}_{A}_{B}_1001.sln16\n", f"{T}_{A}_../_{B}_1001.sln16"],
)  # fmt: skip
def test_other_names_are_left_alone(tmp_path, name):
    assert parse(tmp_path / name) is None


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes and links")
def test_take(tmp_path):
    folders = Folders(tmp_path)
    folders.prepare()
    assert folders.store.stat().st_mode & 0o777 == 0o700
    assert folders.done.stat().st_mode & 0o7777 == 0o2770
    assert folders.calls.stat().st_mode & 0o7777 == 0o2750
    write(folders.done, T, A, A, B, "1001")
    talking = write(folders.live, T, B2, B2, D, "1002")
    cut = write(folders.live, T, D, D, B2, "1003")
    fresh = write(folders.live, T, B, B, A, "1004")
    for path in (talking, cut):
        os.utime(path, (1, 1))
    # Asterisk can write here: a link must not bring another file into a recording.
    secret = tmp_path / "secret"
    secret.write_text("x")
    (folders.done / f"{T}_{A}_{A}_{B}_1009.sln16").symlink_to(secret)
    (folders.done / "other").write_text("x")
    take(folders, {B2}, time.time())
    assert sorted(p.name for p in folders.taken.iterdir()) == [
        f"{T}_{A}_{A}_{B}_1001.sln16", f"{T}_{D}_{D}_{B2}_1003.cut.sln16",
    ]  # fmt: skip
    assert sorted(folders.live.iterdir()) == sorted([talking, fresh])
    assert secret.exists()
    assert plan([p for p in parts(folders.taken) if p.cut]).cut


@pytest.mark.skipif(os.name == "nt", reason="POSIX links")
def test_another_directory_in_our_place(tmp_path):
    """Asterisk can write in the recordings directory, so it could move ours away."""
    folders = Folders(tmp_path / "recordings")
    folders.calls.parent.mkdir()
    folders.prepare()
    assert folders.calls.parent.stat().st_mode & 0o1000  # and it may not rename ours
    folders.calls.rename(tmp_path / "recordings" / "moved")
    folders.calls.symlink_to(tmp_path / "recordings" / "moved")
    with pytest.raises(OSError):
        folders.prepare()
    with pytest.raises(OSError):
        folders.files(f"202701/{A}-{T}")


@pytest.mark.skipif(os.name == "nt", reason="POSIX files")
def test_only_recordings_are_found(tmp_path):
    folders = Folders(tmp_path)
    folders.prepare()
    assert folders.files(f"202701/{A}-{T}").name == f"{A}-{T}"
    for bad in ("", "..", "202701/../../x", f"/202701/{A}-{T}", f"202701/{A}-{T}/.."):
        with pytest.raises(ValueError, match="not a recording"):
            folders.files(bad)
    shutil.rmtree(tmp_path)

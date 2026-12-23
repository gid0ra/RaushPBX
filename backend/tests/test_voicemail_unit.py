"""Voicemail messages read from Asterisk's spool (no database)."""

from datetime import UTC, datetime

import pytest

from rpbx import voicemail


def write_message(root, mailbox, folder, n, msg_id, callerid, origtime=1798063041, duration=9):
    directory = root / "rpbx" / mailbox / folder
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"msg{n:04d}.txt").write_text(
        ";\n; Message Information file\n;\n[message]\n"
        f"origmailbox={mailbox}\ncontext=rpbx-voicemail\ncallerid={callerid}\n"
        f"origtime={origtime}\nmsg_id={msg_id}\nflag=\nduration={duration}\n"
    )
    (directory / f"msg{n:04d}.wav").write_bytes(b"RIFF" + b"\x00" * 40)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('"Reception" <1001>', ("1001", "Reception")),
        ("Reception <1001>", ("1001", "Reception")),
        ("<02155550000>", ("02155550000", "")),
        ("1001", ("1001", "")),
        ("Unknown", ("", "")),
        ("", ("", "")),
    ],
)
def test_parse_caller(value, expected):
    assert voicemail.parse_caller(value) == expected


def test_list_and_count(tmp_path):
    write_message(tmp_path, "1001", "INBOX", 0, "1798063041-00000000", '"Ali" <1002>')
    write_message(tmp_path, "1001", "INBOX", 1, "1798063100-0000000a", "09121234567", 1798063100)
    write_message(tmp_path, "1001", "Old", 0, "1798000000-000000ff", "Unknown", 1798000000, 3)
    # Not messages: a greeting, a broken info file, a message without audio.
    (tmp_path / "rpbx" / "1001" / "unavail.wav").write_bytes(b"x")
    (tmp_path / "rpbx" / "1001" / "Old" / "msg0001.txt").write_text("[message]\nmsg_id=bad\n")
    write_message(tmp_path, "1001", "Old", 2, "1798000001-00000001", "1")
    (tmp_path / "rpbx" / "1001" / "Old" / "msg0002.wav").unlink()

    msgs = voicemail.list_messages(tmp_path, "1001")
    assert [m.id for m in msgs] == [
        "1798063100-0000000a",
        "1798063041-00000000",
        "1798000000-000000ff",
    ]
    first = msgs[1]
    assert first.folder == "new" and first.caller_number == "1002" and first.caller_name == "Ali"
    assert first.received_at == datetime(2026, 12, 23, 21, 57, 21, tzinfo=UTC)
    assert first.duration_seconds == 9
    assert first.audio.name == "msg0000.wav"
    assert msgs[2].folder == "old" and msgs[2].caller_number == ""
    # Counting goes by info files, like Asterisk.
    assert voicemail.counts(tmp_path, "1001") == (2, 3)
    assert voicemail.counts(tmp_path, "1009") == (0, 0)
    assert voicemail.list_messages(tmp_path, "1009") == []
    assert voicemail.find_message(tmp_path, "1001", "1798000000-000000ff").folder == "old"
    assert voicemail.find_message(tmp_path, "1001", "../x") is None
    assert voicemail.find_message(tmp_path, "1001", "1798000000-00000099") is None

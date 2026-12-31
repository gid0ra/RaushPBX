"""The sentence "all agents are busy" once before the first position in a queue."""

import asyncio

import pytest

from rpbx import prompt_files, voices
from rpbx.asterisk.ami import AmiClient, parse_message
from rpbx.queue_voice import FirstPosition

from .test_prompt_files_unit import quiet, recording, tone

FIRST = "rpbx/voices/xx_a_first"


def _music(call="1.1", language=FIRST, queue="rpbx-queue-2200"):
    return {"Event": "MusicOnHoldStart", "Channel": f"PJSIP/{call}", "Uniqueid": call,
            "Language": language, "Context": queue}  # fmt: skip


def test_the_code_changes_after_the_first_position():
    react = FirstPosition()
    assert react(_music()) is None  # the caller enters
    assert react(_music("2.2")) is None  # another caller, on their own
    assert react(_music()) == {
        "Action": "Setvar",
        "Channel": "PJSIP/1.1",
        "Variable": "CHANNEL(language)",
        "Value": "rpbx/voices/xx_a_queue",
    }
    assert react(_music(language="rpbx/voices/xx_a_queue")) is None
    # Entered one queue without hearing a position, then another one: it counts from the start.
    assert react(_music("2.2", queue="rpbx-queue-2201")) is None
    assert react(_music("2.2", queue="rpbx-queue-2201")) is not None
    react(_music("3.3"))
    react({"Event": "Hangup", "Uniqueid": "3.3"})
    assert react.waiting == {}


def _block(msg):
    return ("".join(f"{k}: {v}\r\n" for k, v in msg.items()) + "\r\n").encode()


def test_listening_to_asterisk():
    got = []

    async def asterisk(reader, writer):
        async def read():
            return parse_message((await reader.readuntil(b"\r\n\r\n")).decode())

        writer.write(b"Asterisk Call Manager/11.0.0\r\n")
        login = await read()
        assert login["Events"] == "call"
        writer.write(_block({"Response": "Success", "ActionID": login["ActionID"]}))
        writer.write(_block(_music()) + _block(_music()))
        got.append(await read())
        writer.close()

    async def go():
        server = await asyncio.start_server(asterisk, "127.0.0.1", 0)
        async with server:
            port = server.sockets[0].getsockname()[1]
            await AmiClient("127.0.0.1", port, "rpbx", "pw").listen("call", FirstPosition())

    asyncio.run(asyncio.wait_for(go(), 10))  # ends with the connection
    assert got[0]["Action"] == "Setvar" and got[0]["Value"].endswith("_queue")


def _voice(language):
    return voices.english_with({}, None) if language == "en" else voices.Voice(
        id="a", language=language, names={"en": "A"}, code="a", files=frozenset())  # fmt: skip


@pytest.mark.parametrize("language", ["fa", "en"])
def test_the_sounds_of_the_first_position(tmp_path, language):
    voice = _voice(language)
    folder = tmp_path / voices.FOLDER / voice.folder_name
    folder.mkdir(parents=True)
    english = tmp_path / "english"
    english.mkdir()

    def add(name, ms):
        prompt_files.write_wav(folder / f"{name}.wav", recording(tone(ms), quiet(0)).tobytes())

    def publish():
        return prompt_files.publish_first(tmp_path, voice, english)

    assert publish() is False
    add(prompt_files.ALL_BUSY, 1000)
    assert publish() is False  # nothing to put it before
    add("queue-thereare", 500)
    for name in ("queue-thereare", "queue-youarenext"):
        (english / f"{name}.ulaw").write_bytes(b"\xff" * 8 * 300)
    # Only an English voice may be completed with the prompts of Asterisk.
    if language != "en":
        assert publish() is False
        add("queue-youarenext", 300)
    assert publish() is True
    first = folder.with_name(folder.name + "_first")
    length = {p.stem: len(prompt_files.read_wav(p)) // 16 for p in first.iterdir()}
    assert length == {"queue-thereare": 1900, "queue-youarenext": 1700}
    before = {p: p.stat().st_mtime_ns for p in first.iterdir()}
    assert publish() is True  # nothing is written again
    assert before == {p: p.stat().st_mtime_ns for p in first.iterdir()}

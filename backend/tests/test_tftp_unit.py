"""TFTP server (rpbx.tftp) and the window rules (rpbx.tftp_window), on loopback UDP."""

import asyncio
import ipaddress
import struct

import pytest

from rpbx import tftp, tftp_window
from rpbx.networks import PhoneNetworks


def _rrq(name: str, mode: str = "octet", **options: str) -> bytes:
    body = name.encode() + b"\0" + mode.encode() + b"\0"
    for key, value in options.items():
        body += key.encode() + b"\0" + value.encode() + b"\0"
    return struct.pack("!H", tftp.OP_RRQ) + body


def test_parse_request():
    req = tftp.parse_request(_rrq("SEP001EBE123456.cnf.xml", "OCTET", blksize="1024"))
    assert (req.file_name, req.mode, req.options) == (
        "SEP001EBE123456.cnf.xml",
        "octet",
        {"blksize": "1024"},
    )
    for bad in (b"\0\1", b"\0\3abc\0octet\0", b"\0\1abc\0mail\0", b"\0\1abc\0octet"):
        with pytest.raises(tftp.TftpError):
            tftp.parse_request(bad)


def test_negotiate():
    assert tftp.negotiate({"blksize": "9000", "tsize": "0"}, 1234) == {
        "blksize": str(tftp.MAX_BLKSIZE),
        "tsize": "1234",
    }
    assert tftp.negotiate({"blksize": "256", "timeout": "999", "x": "1"}, 0) == {}
    assert tftp.transfer_deadline(10) == tftp.MIN_TRANSFER_SECONDS
    assert tftp.transfer_deadline(64 * 1024 * 1024) == 64 * 1024 * 1024 / tftp.MIN_RATE
    assert tftp.negotiate({"timeout": "60"}, 0) == {"timeout": str(tftp.MAX_TIMEOUT)}
    assert tftp.to_netascii(b"a\nb\r\n") == b"a\r\nb\r\n"


class _Client(asyncio.DatagramProtocol):
    def __init__(self):
        self.packets: asyncio.Queue = asyncio.Queue()

    def datagram_received(self, data, addr):
        self.packets.put_nowait((data, addr))


async def _fetch(port: int, name: str, **options: str) -> tuple[bytes | None, int | None]:
    """A minimal TFTP client: returns (content, None) or (None, error code)."""
    loop = asyncio.get_running_loop()
    transport, client = await loop.create_datagram_endpoint(_Client, local_addr=("127.0.0.1", 0))
    try:
        transport.sendto(_rrq(name, **options), ("127.0.0.1", port))
        content = b""
        blksize = 512
        while True:
            data, addr = await asyncio.wait_for(client.packets.get(), 3)
            op, value = struct.unpack("!HH", data[:4])
            if op == tftp.OP_ERROR:
                return None, value
            if op == tftp.OP_OACK:
                fields = data[2:].split(b"\0")
                opts = dict(zip(fields[0::2], fields[1::2], strict=False))
                blksize = int(opts.get(b"blksize", b"512"))
                transport.sendto(struct.pack("!HH", tftp.OP_ACK, 0), addr)
                continue
            assert op == tftp.OP_DATA
            content += data[4:]
            transport.sendto(struct.pack("!HH", tftp.OP_ACK, value), addr)
            if len(data) - 4 < blksize:
                return content, None
    finally:
        transport.close()


async def _server(files: dict[str, bytes], lan: str = "127.0.0.0/8", refused: list | None = None):
    async def resolver(name: str, ip: str) -> bytes:
        if name not in files:
            raise tftp.Refused("not_found")
        return files[name]

    async def on_refused(name: str, ip: str, reason: str) -> None:
        if refused is not None:
            refused.append((name, reason))

    allowed = PhoneNetworks(None, None)
    allowed.networks = [ipaddress.IPv4Network(lan)]
    loop = asyncio.get_running_loop()
    transport, server = await loop.create_datagram_endpoint(
        lambda: tftp.TftpServer(resolver, "127.0.0.1", allowed.allows, on_refused=on_refused),
        local_addr=("127.0.0.1", 0),
    )
    return server, transport.get_extra_info("sockname")[1]


def test_transfers():
    async def run():
        files = {"small.txt": b"hello", "exact.bin": b"x" * 1024, "big.bin": bytes(range(256)) * 40}
        server, port = await _server(files)
        try:
            assert await _fetch(port, "small.txt") == (b"hello", None)
            assert await _fetch(port, "./small.txt") == (b"hello", None)
            assert await _fetch(port, "exact.bin") == (b"x" * 1024, None)  # empty last block
            assert await _fetch(port, "big.bin", blksize="1400", tsize="0") == (
                files["big.bin"],
                None,
            )
            assert await _fetch(port, "missing") == (None, tftp.ERR_NOT_FOUND)
        finally:
            await server.close()

    asyncio.run(run())


def test_only_a_leading_dot_slash_is_accepted():
    assert tftp.plain_name("./SIP001EBE123456.cnf") == "SIP001EBE123456.cnf"
    paths = [
        "../a",
        "/a",
        "./../a",
        "././a",
        ".//a",
        "./b/a",
        "b/a",
        "b/../a",
        "..",
        ".\\a",
        "..\\a",
    ]
    for name in paths:
        with pytest.raises(tftp.Refused) as refused:
            tftp.plain_name(name)
        assert refused.value.reason == "path"

    async def run():
        seen: list = []
        server, port = await _server({"a": b"1"}, refused=seen)
        try:
            assert await _fetch(port, "./a") == (b"1", None)
            for name in paths:
                assert await _fetch(port, name) == (None, tftp.ERR_NOT_FOUND), name
            for _ in range(3):  # asked again and again: reported once
                assert await _fetch(port, "RINGLIST.DAT") == (None, tftp.ERR_NOT_FOUND)
        finally:
            await server.close()
        assert seen == [*((name, "path") for name in paths), ("RINGLIST.DAT", "not_found")]

    asyncio.run(run())


def test_refusals_are_reported_with_a_limit():
    limit = tftp.RefusalLimit()
    assert limit.allows("a", "192.0.2.1", "closed", 0)
    assert not limit.allows("a", "192.0.2.1", "closed", 59)
    assert limit.allows("a", "192.0.2.1", "not_found", 59)  # another reason
    assert limit.allows("a", "192.0.2.1", "closed", 61)
    # Ever new names or addresses do not fill the log either.
    limit = tftp.RefusalLimit()
    allowed = sum(limit.allows(f"f{i}", f"192.0.2.{i % 250}", "path", 1) for i in range(5000))
    assert allowed == tftp.REFUSED_PER_MINUTE == len(limit._seen)
    assert limit.allows("later", "192.0.2.1", "path", 62)


def test_write_refused_and_lan_only():
    async def run():
        seen: list = []
        server, port = await _server({"a": b"1"}, refused=seen)
        loop = asyncio.get_running_loop()
        transport, client = await loop.create_datagram_endpoint(
            _Client, local_addr=("127.0.0.1", 0)
        )
        try:
            wrq = struct.pack("!H", tftp.OP_WRQ) + b"a\0octet\0"
            transport.sendto(wrq, ("127.0.0.1", port))
            data, _ = await asyncio.wait_for(client.packets.get(), 3)
            assert struct.unpack("!HH", data[:4]) == (tftp.OP_ERROR, tftp.ERR_ACCESS)
            # An ERROR (or ACK, DATA) sent to port 69 is never answered: no reply loops.
            transport.sendto(tftp.error_packet(0, "x"), ("127.0.0.1", port))
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(client.packets.get(), 0.5)
            transport.sendto(b"\0\1abc", ("127.0.0.1", port))
            data, _ = await asyncio.wait_for(client.packets.get(), 3)
            assert struct.unpack("!HH", data[:4]) == (tftp.OP_ERROR, tftp.ERR_ILLEGAL)
            assert seen == [("a", "read_only"), ("", "malformed")]
        finally:
            transport.close()
            await server.close()

        seen = []
        outside, port = await _server({"a": b"1"}, lan="192.0.2.0/24", refused=seen)
        try:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(_fetch(port, "a"), 1)
        finally:
            await outside.close()
        assert seen == [("", "outside_networks")]

    asyncio.run(run())


def _contact(aor: str, uri: str, expires: str) -> dict[str, str]:
    return {
        "Event": "ContactList",
        "ObjectName": f"{aor};@abc",
        "Aor": aor,
        "Uri": uri,
        "ExpirationTime": expires,
    }


def test_window_closes_on_a_new_registration():
    before = [
        _contact("1001", "sip:1001@192.0.2.50:5060", "1000"),
        _contact("1002", "sip:1002@192.0.2.51:5060", "1000"),
    ]
    window = tftp_window.Window(
        number="1001", opened_at=0, contacts=tftp_window.contact_marks(before, "1001")
    )
    assert window.contacts == ["sip:1001@192.0.2.50:5060|1000"]
    assert not tftp_window.registered_since(window, before)
    # Another extension registering does not count.
    other = [*before, _contact("1002", "sip:1002@192.0.2.51:5060", "2000")]
    assert not tftp_window.registered_since(window, other)
    # The phone unregistering (contact gone) does not count either.
    assert not tftp_window.registered_since(window, before[1:])
    # A fresh REGISTER (expiry moved) or a new contact does.
    assert tftp_window.registered_since(
        window, [_contact("1001", "sip:1001@192.0.2.50:5060", "1100")]
    )
    assert tftp_window.registered_since(
        window, [*before, _contact("1001", "sip:1001@192.0.2.77:5060", "1000")]
    )
    # Unknown contacts at opening: only the time limit closes the window.
    blind = tftp_window.Window(number="1001", opened_at=0, contacts=None)
    assert not tftp_window.registered_since(blind, other)

"""NAT address: validation, STUN response parsing, a STUN round trip and rendering."""

import asyncio
import socket
import struct

import pytest

from rpbx.asterisk.render import PJSIP_FILE, render
from rpbx.errors import AppError
from rpbx.network import (
    _MAGIC,
    detect_public_address,
    parse_binding_response,
    validate_public_address,
)

TID = bytes(range(12))


def _response(ip: str, attr: int = 0x0020, tid: bytes = TID, msg: int = 0x0101) -> bytes:
    raw = int.from_bytes(socket.inet_aton(ip), "big")
    if attr == 0x0020:
        raw ^= _MAGIC
    value = struct.pack("!BBH", 0, 1, 5060) + raw.to_bytes(4, "big")
    body = struct.pack("!HH", 0x8022, 3) + b"abc\x00" + struct.pack("!HH", attr, len(value)) + value
    return struct.pack("!HHI", msg, len(body), _MAGIC) + tid + body


@pytest.mark.parametrize("value", ["", "  ", None])
def test_empty_address_means_no_nat(value):
    assert validate_public_address(value) is None


def test_valid_addresses():
    assert validate_public_address(" 203.0.113.7 ") == "203.0.113.7"
    assert validate_public_address("10.0.0.5") == "10.0.0.5"  # e.g. a VPN address


@pytest.mark.parametrize(
    "value",
    ["127.0.0.1", "0.0.0.0", "224.0.0.1", "169.254.1.1", "255.255.255.255", "1.2.3", "x", "::1"],
)
def test_invalid_addresses(value):
    with pytest.raises(AppError) as err:
        validate_public_address(value)
    assert err.value.code == "network.invalid_address"


def test_parse_xor_and_plain_mapped_address():
    assert parse_binding_response(_response("198.51.100.20"), TID) == "198.51.100.20"
    assert parse_binding_response(_response("198.51.100.21", attr=0x0001), TID) == "198.51.100.21"


def test_parse_rejects_wrong_transaction_type_or_garbage():
    assert parse_binding_response(_response("198.51.100.20", tid=bytes(12)), TID) is None
    assert parse_binding_response(_response("198.51.100.20", msg=0x0111), TID) is None
    assert parse_binding_response(b"\x00" * 10, TID) is None


def test_detect_against_a_local_stun_server():
    async def run():
        loop = asyncio.get_running_loop()

        class Server(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, data, addr):
                self.transport.sendto(_response("192.0.2.44", tid=data[8:20]), addr)

        transport, _ = await loop.create_datagram_endpoint(Server, local_addr=("127.0.0.1", 0))
        port = transport.get_extra_info("sockname")[1]
        try:
            return await detect_public_address(f"127.0.0.1:{port}", timeout=1.5)
        finally:
            transport.close()

    assert asyncio.run(run()) == "192.0.2.44"


def test_detect_returns_none_without_answer():
    async def run():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        try:
            return await detect_public_address(f"127.0.0.1:{port}", timeout=0.3)
        finally:
            sock.close()

    assert asyncio.run(run()) is None
    assert asyncio.run(detect_public_address("no-such-host.invalid:3478", timeout=0.3)) is None


def test_render_appends_the_public_address_to_the_transport():
    assert "[transport-udp](+)" not in render([])[PJSIP_FILE]
    out = render([], public_address="203.0.113.7")[PJSIP_FILE]
    assert out.endswith(
        "[transport-udp](+)\n"
        "external_media_address = 203.0.113.7\n"
        "external_signaling_address = 203.0.113.7\n"
    )
    with pytest.raises(ValueError):
        render([], public_address="203.0.113.7\nexternal_media_address = 1.1.1.1")

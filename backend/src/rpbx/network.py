"""NAT: the public address Asterisk announces to providers, and a STUN lookup to find it."""

import asyncio
import ipaddress
import secrets
import socket
import struct

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.errors import AppError
from rpbx.models import AppSetting

PUBLIC_ADDRESS_KEY = "network.public_address"

_MAGIC = 0x2112A442
_BINDING_REQUEST = 0x0001
_BINDING_SUCCESS = 0x0101
_XOR_MAPPED_ADDRESS = 0x0020
_MAPPED_ADDRESS = 0x0001


def validate_public_address(value: str | None) -> str | None:
    """A public IPv4 address, or None for "no NAT"."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        raise AppError(
            422, "network.invalid_address", "Public address: an IPv4 address such as 203.0.113.7"
        ) from None
    if ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_reserved or ip.is_link_local:
        raise AppError(422, "network.invalid_address", "This address cannot be used as public")
    return str(ip)


async def public_address(db: AsyncSession) -> str | None:
    row = await db.scalar(select(AppSetting).where(AppSetting.key == PUBLIC_ADDRESS_KEY))
    if row is None or not isinstance(row.value, str):
        return None
    try:
        return validate_public_address(row.value)
    except AppError:
        return None


def parse_binding_response(data: bytes, transaction_id: bytes) -> str | None:
    """IPv4 address from a STUN Binding success response (RFC 5389), or None."""
    if len(data) < 20:
        return None
    msg_type, length, magic = struct.unpack("!HHI", data[:8])
    if msg_type != _BINDING_SUCCESS or magic != _MAGIC or data[8:20] != transaction_id:
        return None
    body = data[20 : 20 + length]
    found: str | None = None
    pos = 0
    while pos + 4 <= len(body):
        attr, alen = struct.unpack("!HH", body[pos : pos + 4])
        value = body[pos + 4 : pos + 4 + alen]
        pos += 4 + alen + (-alen % 4)
        if len(value) < 8 or value[1] != 0x01:  # IPv4 only
            continue
        raw = int.from_bytes(value[4:8], "big")
        if attr == _XOR_MAPPED_ADDRESS:
            return str(ipaddress.IPv4Address(raw ^ _MAGIC))
        if attr == _MAPPED_ADDRESS and found is None:
            found = str(ipaddress.IPv4Address(raw))
    return found


class _StunProtocol(asyncio.DatagramProtocol):
    def __init__(self, transaction_id: bytes) -> None:
        self.transaction_id = transaction_id
        self.result: asyncio.Future[str | None] = asyncio.get_running_loop().create_future()

    def datagram_received(self, data: bytes, addr) -> None:
        address = parse_binding_response(data, self.transaction_id)
        if address and not self.result.done():
            self.result.set_result(address)

    def error_received(self, exc: Exception) -> None:
        if not self.result.done():
            self.result.set_result(None)


async def detect_public_address(server: str, timeout: float = 3.0) -> str | None:
    """Ask a STUN server which address our packets come from. None when there is no answer."""
    host, _, port = server.rpartition(":")
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(
            host, int(port), family=socket.AF_INET, type=socket.SOCK_DGRAM
        )
    except (OSError, ValueError):
        return None
    if not infos:
        return None
    transaction_id = secrets.token_bytes(12)
    request = struct.pack("!HHI", _BINDING_REQUEST, 0, _MAGIC) + transaction_id
    transport, protocol = await loop.create_datagram_endpoint(
        lambda: _StunProtocol(transaction_id), remote_addr=infos[0][4]
    )
    try:
        for _ in range(3):
            transport.sendto(request)
            try:
                return await asyncio.wait_for(asyncio.shield(protocol.result), timeout / 3)
            except TimeoutError:
                continue
        return None
    finally:
        transport.close()

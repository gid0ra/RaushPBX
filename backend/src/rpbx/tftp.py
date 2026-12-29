"""A small read-only TFTP server (RFC 1350, options RFC 2347/2348/2349) for Cisco 79xx phones.

Runs inside rpbx-prov on the PBX's LAN address, UDP 69. It only answers read requests from
the phone networks; what a file name gives is decided by a resolver (rpbx.provisioning). Writes
are refused. Each transfer uses its own UDP port, as the protocol requires.
"""

import asyncio
import contextlib
import logging
import struct
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

OP_RRQ, OP_WRQ, OP_DATA, OP_ACK, OP_ERROR, OP_OACK = 1, 2, 3, 4, 5, 6
ERR_UNDEFINED, ERR_NOT_FOUND, ERR_ACCESS = 0, 1, 2
ERR_ILLEGAL, ERR_UNKNOWN_TID, ERR_OPTION = 4, 5, 8

DEFAULT_BLKSIZE = 512
MIN_BLKSIZE = 512  # smaller blocks are not offered (more packets, longer transfers)
MAX_BLKSIZE = 1468  # fits an Ethernet frame without IP fragments
RETRIES = 5
DEFAULT_TIMEOUT = 2.0
MAX_TIMEOUT = 5  # a client may not ask for longer waits (it would hold a transfer slot)
MAX_FILE_NAME = 128
# Every transfer ends after this long, or longer for big files at MIN_RATE bytes a second.
MIN_TRANSFER_SECONDS = 60
MIN_RATE = 16 * 1024
# netascii means a copy of the file in memory; only small (generated) files get it.
MAX_NETASCII_BYTES = 1024 * 1024

# A resolver gets (file name, client address) and returns the file's bytes, or raises Refused.
Resolver = Callable[[str, str], Awaitable[bytes]]
# Called with (file name, client address, reason) for a refused request (see RefusalLimit).
OnRefused = Callable[[str, str, str], Awaitable[None]]

REFUSED_REPEAT_SECONDS = 60  # the same refusal is reported once in this time
REFUSED_PER_MINUTE = 30  # and all refusals together at most this often


class Refused(Exception):
    """A request that gets no file; ``reason`` is a short code for the log and the audit log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class TftpError(ValueError):
    pass


@dataclass(frozen=True)
class Request:
    opcode: int
    file_name: str
    mode: str
    options: dict[str, str]


class RefusalLimit:
    """Which refusals are reported: anybody can send requests, so the log must not grow with
    them. In memory; the number of remembered refusals is bounded by the limit per minute."""

    def __init__(self) -> None:
        self._seen: dict[tuple[str, str, str], float] = {}
        self._times: list[float] = []
        self._dropped = 0

    def allows(self, name: str, ip: str, reason: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        self._seen = {k: t for k, t in self._seen.items() if now - t < REFUSED_REPEAT_SECONDS}
        self._times = [t for t in self._times if now - t < 60]
        if (name, ip, reason) in self._seen:
            return False
        if len(self._times) >= REFUSED_PER_MINUTE:
            if self._dropped == 0:
                log.warning("tftp: too many refused requests, not all of them are logged")
            self._dropped += 1
            return False
        self._dropped = 0
        self._seen[(name, ip, reason)] = now
        self._times.append(now)
        return True


def plain_name(name: str) -> str:
    """The file name without the "./" that Cisco 7940/7960 phones put before it in the second
    stage of their start. Every other path is refused."""
    name = name.removeprefix("./")
    if "/" in name or "\\" in name or ".." in name:
        raise Refused("path")
    return name


def parse_request(data: bytes) -> Request:
    if len(data) < 4:
        raise TftpError("short packet")
    (opcode,) = struct.unpack("!H", data[:2])
    if opcode not in (OP_RRQ, OP_WRQ):
        raise TftpError("not a request")
    parts = data[2:].split(b"\0")
    if len(parts) < 3 or parts[-1] != b"":
        raise TftpError("malformed request")
    fields = [p.decode("ascii", errors="strict") for p in parts[:-1]]
    file_name, mode, rest = fields[0], fields[1].lower(), fields[2:]
    if not file_name or len(file_name) > MAX_FILE_NAME:
        raise TftpError("bad file name")
    if mode not in ("octet", "netascii"):
        raise TftpError("unsupported mode")
    options = {}
    for i in range(0, len(rest) - 1, 2):
        options[rest[i].lower()] = rest[i + 1]
    return Request(opcode, file_name, mode, options)


def error_packet(code: int, message: str) -> bytes:
    return struct.pack("!HH", OP_ERROR, code) + message.encode("ascii") + b"\0"


def data_packet(block: int, payload: bytes) -> bytes:
    return struct.pack("!HH", OP_DATA, block & 0xFFFF) + payload


def negotiate(options: dict[str, str], size: int) -> dict[str, str]:
    """The options this server accepts, with the values it will use (RFC 2347)."""
    accepted: dict[str, str] = {}
    if "blksize" in options:
        with contextlib.suppress(ValueError):
            value = int(options["blksize"])
            if value >= MIN_BLKSIZE:
                accepted["blksize"] = str(min(value, MAX_BLKSIZE))
    if "tsize" in options:
        accepted["tsize"] = str(size)
    if "timeout" in options:
        with contextlib.suppress(ValueError):
            value = int(options["timeout"])
            if 1 <= value <= 255:
                accepted["timeout"] = str(min(value, MAX_TIMEOUT))
    return accepted


def transfer_deadline(size: int) -> float:
    return max(MIN_TRANSFER_SECONDS, size / MIN_RATE)


def oack_packet(options: dict[str, str]) -> bytes:
    body = b"".join(k.encode() + b"\0" + v.encode() + b"\0" for k, v in options.items())
    return struct.pack("!H", OP_OACK) + body


def to_netascii(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\r\0").replace(b"\n", b"\r\n")


class _TransferProtocol(asyncio.DatagramProtocol):
    def __init__(self, peer: tuple[str, int]) -> None:
        self.peer = peer
        self.packets: asyncio.Queue[bytes] = asyncio.Queue()
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if addr[:2] != self.peer[:2]:
            return  # another sender on this transfer's port: ignored, never answered
        self.packets.put_nowait(data)


async def send_file(
    data: bytes,
    peer: tuple[str, int],
    local_host: str,
    options: dict[str, str],
    *,
    timeout: float = DEFAULT_TIMEOUT,
) -> bool:
    """Send one file to ``peer`` from a new UDP port; True when the last block was acknowledged."""
    loop = asyncio.get_running_loop()
    transport, proto = await loop.create_datagram_endpoint(
        lambda: _TransferProtocol(peer), local_addr=(local_host, 0)
    )
    try:
        accepted = negotiate(options, len(data))
        blksize = int(accepted.get("blksize", DEFAULT_BLKSIZE))
        wait = float(accepted.get("timeout", timeout))

        async def exchange(packet: bytes, expect_block: int) -> bool:
            for _ in range(RETRIES):
                transport.sendto(packet, peer)
                deadline = loop.time() + wait
                while (left := deadline - loop.time()) > 0:
                    try:
                        reply = await asyncio.wait_for(proto.packets.get(), left)
                    except TimeoutError:
                        break
                    if len(reply) < 4:
                        continue
                    op, block = struct.unpack("!HH", reply[:4])
                    if op == OP_ERROR:
                        return False
                    if op == OP_ACK and block == expect_block & 0xFFFF:
                        return True
                    # A duplicate ACK of an older block: keep waiting, do not resend
                    # (avoids the "sorcerer's apprentice" bug of RFC 1350).
            return False

        if accepted and not await exchange(oack_packet(accepted), 0):
            return False
        block = 1
        offset = 0
        while True:
            chunk = data[offset : offset + blksize]
            if not await exchange(data_packet(block, chunk), block):
                return False
            if len(chunk) < blksize:
                return True
            offset += blksize
            block += 1
    finally:
        transport.close()


class TftpServer(asyncio.DatagramProtocol):
    """Listens for read requests; every transfer runs in its own task and UDP port."""

    def __init__(
        self,
        resolver: Resolver,
        local_host: str,
        allowed: Callable[[str], bool],
        *,
        requests_per_minute: int = 120,
        max_transfers: int = 32,
        max_transfers_per_client: int = 4,
        on_refused: OnRefused | None = None,
    ) -> None:
        self.resolver = resolver
        self.local_host = local_host
        self.allowed = allowed
        self.requests_per_minute = requests_per_minute
        self.max_transfers = max_transfers
        self.max_transfers_per_client = max_transfers_per_client
        self.transport: asyncio.DatagramTransport | None = None
        self.tasks: set[asyncio.Task] = set()
        self.on_refused = on_refused
        self.refusals = RefusalLimit()
        self._reports: set[asyncio.Task] = set()
        self._active: dict[str, int] = defaultdict(int)
        self._counts: dict[tuple[str, int], int] = defaultdict(int)

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def _reply_error(self, addr: tuple[str, int], code: int, message: str) -> None:
        if self.transport is not None:
            self.transport.sendto(error_packet(code, message), addr)

    def _refused(self, name: str, ip: str, reason: str) -> None:
        if not self.refusals.allows(name, ip, reason):
            return
        log.warning("tftp: %r for %s refused: %s", name, ip, reason)
        if self.on_refused is not None:
            task = asyncio.create_task(self._report(name, ip, reason))
            self._reports.add(task)
            task.add_done_callback(self._reports.discard)

    async def _report(self, name: str, ip: str, reason: str) -> None:
        try:
            await self.on_refused(name, ip, reason)  # type: ignore[misc]
        except Exception:
            log.exception("tftp: a refused request was not written to the audit log")

    def _over_limit(self, ip: str) -> bool:
        minute = int(time.time() // 60)
        for key in [k for k in self._counts if k[1] < minute - 1]:
            del self._counts[key]
        self._counts[(ip, minute)] += 1
        return (
            self._counts[(ip, minute)] > self.requests_per_minute
            or len(self.tasks) >= self.max_transfers
            or self._active[ip] >= self.max_transfers_per_client
        )

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        ip = addr[0]
        if len(data) < 2 or struct.unpack("!H", data[:2])[0] not in (OP_RRQ, OP_WRQ):
            return  # DATA, ACK, ERROR, OACK or noise on port 69: never answered (no reply loops)
        if not self.allowed(ip):
            self._refused("", ip, "outside_networks")
            return  # outside the phone networks: no answer at all
        if self._over_limit(ip):
            self._refused("", ip, "too_many_requests")
            return  # over the limits: dropped without a reply
        try:
            request = parse_request(data)
        except (TftpError, UnicodeDecodeError):
            self._refused("", ip, "malformed")
            self._reply_error(addr, ERR_ILLEGAL, "Illegal TFTP operation")
            return
        if request.opcode == OP_WRQ:
            self._refused(request.file_name, ip, "read_only")
            self._reply_error(addr, ERR_ACCESS, "Read only")
            return
        task = asyncio.create_task(self._serve(request, addr))
        self.tasks.add(task)
        self._active[ip] += 1

        def done(t: asyncio.Task) -> None:
            self.tasks.discard(t)
            self._active[ip] -= 1
            if self._active[ip] <= 0:
                self._active.pop(ip, None)

        task.add_done_callback(done)

    async def _serve(self, request: Request, addr: tuple[str, int]) -> None:
        try:
            content = await self.resolver(plain_name(request.file_name), addr[0])
        except Refused as exc:
            self._refused(request.file_name, addr[0], exc.reason)
            self._reply_error(addr, ERR_NOT_FOUND, "File not found")
            return
        except Exception:
            log.exception("tftp: %s for %s failed", request.file_name, addr[0])
            self._reply_error(addr, ERR_UNDEFINED, "Server error")
            return
        if request.mode == "netascii":
            if len(content) > MAX_NETASCII_BYTES:
                self._refused(request.file_name, addr[0], "octet_only")
                self._reply_error(addr, ERR_ILLEGAL, "Use octet mode")
                return
            content = to_netascii(content)
        try:
            async with asyncio.timeout(transfer_deadline(len(content))):
                ok = await send_file(content, addr, self.local_host, request.options)
        except TimeoutError:
            ok = False
        log.info("tftp: %s to %s %s", request.file_name, addr[0], "sent" if ok else "not finished")

    async def close(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        if self.tasks or self._reports:
            await asyncio.gather(*self.tasks, *self._reports, return_exceptions=True)
        if self.transport is not None:
            self.transport.close()

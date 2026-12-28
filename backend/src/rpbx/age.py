"""Encryption with a pass phrase in the age format, version 1 (https://age-encryption.org/v1).

An open, reviewed format instead of an own one: a backup can also be opened without RaushPBX,
with ``age -d file``. Only the pass phrase ("scrypt") recipient is implemented. Data is read and
written as a stream; every 64 KiB chunk is authenticated, and so are the order and the end.
"""

import base64
import io
import os
import re
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, hmac
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

VERSION = b"age-encryption.org/v1"
MAGIC = VERSION + b"\n-> scrypt "  # the beginning of every file made here
WORK_FACTOR = 17  # 2^17 * 1 KiB = 128 MiB of memory for every guess
MAX_WORK_FACTOR = 20  # a file must not be able to use up the memory
CHUNK = 64 * 1024
_TAG = 16
_HEADER = re.compile(
    rb"age-encryption\.org/v1\n"
    rb"-> scrypt ([A-Za-z0-9+/]{22}) ([1-9][0-9]?)\n"
    rb"([A-Za-z0-9+/]{43})\n"
    rb"--- ([A-Za-z0-9+/]{43})\n"
)
_MAX_HEADER = 256


class AgeError(Exception):
    """Not a file of this kind, or damaged."""


class WrongPassphrase(AgeError):
    pass


def _b64(data: bytes) -> bytes:
    return base64.b64encode(data).rstrip(b"=")


def _unb64(data: bytes) -> bytes:
    return base64.b64decode(data + b"=" * (-len(data) % 4))


def _wrap_key(passphrase: str, salt: bytes, work_factor: int) -> ChaCha20Poly1305:
    kdf = Scrypt(salt=VERSION + b"/scrypt" + salt, length=32, n=1 << work_factor, r=8, p=1)
    return ChaCha20Poly1305(kdf.derive(passphrase.encode()))


def _hkdf(key: bytes, salt: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(key)


def _mac(file_key: bytes, header: bytes) -> hmac.HMAC:
    mac = hmac.HMAC(_hkdf(file_key, b"", b"header"), hashes.SHA256())
    mac.update(header)
    return mac


def _nonce(counter: int, last: bool) -> bytes:
    return counter.to_bytes(11, "big") + (b"\x01" if last else b"\x00")


class Writer(io.RawIOBase):
    """Encrypts what is written to it. ``close`` writes the end; without it the file is invalid.
    The underlying file stays open."""

    def __init__(self, file: BinaryIO, passphrase: str, work_factor: int = WORK_FACTOR) -> None:
        super().__init__()
        self._file = file
        file_key, salt, nonce = os.urandom(16), os.urandom(16), os.urandom(16)
        wrapped = _wrap_key(passphrase, salt, work_factor).encrypt(bytes(12), file_key, None)
        header = b"%s\n-> scrypt %s %d\n%s\n---" % (VERSION, _b64(salt), work_factor, _b64(wrapped))
        file.write(header + b" " + _b64(_mac(file_key, header).finalize()) + b"\n" + nonce)
        self._key = ChaCha20Poly1305(_hkdf(file_key, nonce, b"payload"))
        self._buffer = bytearray()
        self._counter = 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self._buffer += data
        while len(self._buffer) > CHUNK:  # the last chunk is known only at the end
            self._chunk(bytes(self._buffer[:CHUNK]), last=False)
            del self._buffer[:CHUNK]
        return len(data)

    def _chunk(self, data: bytes, last: bool) -> None:
        self._file.write(self._key.encrypt(_nonce(self._counter, last), data, None))
        self._counter += 1

    def close(self) -> None:
        if not self.closed:
            self._chunk(bytes(self._buffer), last=True)
        super().close()


class Reader(io.RawIOBase):
    """Decrypts a file. Raises AgeError as soon as something does not fit; data counts as
    complete only when ``read`` has returned the end."""

    def __init__(self, file: BinaryIO, passphrase: str) -> None:
        super().__init__()
        self._file = file
        start = file.read(_MAX_HEADER)
        match = _HEADER.match(start)
        if match is None:
            raise AgeError("not a file encrypted with a pass phrase")
        salt, work_factor, wrapped, mac = match.groups()
        if int(work_factor) > MAX_WORK_FACTOR:
            raise AgeError("the work factor is too high")
        try:
            file_key = _wrap_key(passphrase, _unb64(salt), int(work_factor)).decrypt(
                bytes(12), _unb64(wrapped), None
            )
        except InvalidTag:
            raise WrongPassphrase("wrong pass phrase") from None
        header = start[: match.start(4) - 1]
        try:
            _mac(file_key, header).verify(_unb64(mac))
        except Exception:
            raise AgeError("the header is damaged") from None
        rest = start[match.end() :]
        nonce, self._ahead = rest[:16], rest[16:]
        self._key = ChaCha20Poly1305(_hkdf(file_key, nonce, b"payload"))
        self._counter = 0
        self._plain = b""
        self._ended = False

    def readable(self) -> bool:
        return True

    def _next_chunk(self) -> None:
        # One byte more than a chunk tells whether this is the last one.
        want = CHUNK + _TAG + 1
        while len(self._ahead) < want and (more := self._file.read(want - len(self._ahead))):
            self._ahead += more
        last = len(self._ahead) < want
        data, self._ahead = self._ahead[: CHUNK + _TAG], self._ahead[CHUNK + _TAG :]
        try:
            self._plain = self._key.decrypt(_nonce(self._counter, last), data, None)
        except (InvalidTag, ValueError):
            raise AgeError("the file is damaged or not complete") from None
        if not self._plain and self._counter:
            raise AgeError("the file is damaged")
        self._counter += 1
        self._ended = last

    def readinto(self, buffer) -> int:
        while not self._plain and not self._ended:
            self._next_chunk()
        count = min(len(buffer), len(self._plain))
        buffer[:count] = self._plain[:count]
        self._plain = self._plain[count:]
        return count

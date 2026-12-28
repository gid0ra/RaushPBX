"""Our age format against another implementation (pyrage, the Rust one), and damaged files."""

import io
import os

import pytest
from pyrage import passphrase as other

from rpbx import age

PASS = "correct horse battery"
SIZES = [0, 1, age.CHUNK - 1, age.CHUNK, age.CHUNK + 1, 3 * age.CHUNK, 3 * age.CHUNK + 7]


def encrypt(data, step=10_000):
    out = io.BytesIO()
    with age.Writer(out, PASS, work_factor=10) as writer:
        for i in range(0, len(data), step):
            writer.write(data[i : i + step])
    return out.getvalue()


def decrypt(data, passphrase=PASS):
    return io.BufferedReader(age.Reader(io.BytesIO(data), passphrase)).read()


@pytest.mark.parametrize("size", SIZES)
def test_both_ways_with_the_other_implementation(size):
    data = os.urandom(size)
    assert other.decrypt(encrypt(data), PASS) == data
    assert decrypt(other.encrypt(data, PASS)) == data
    assert decrypt(encrypt(data)) == data


def test_wrong_passphrase():
    with pytest.raises(age.WrongPassphrase):
        decrypt(encrypt(b"x"), "correct horse batterz")


def test_every_damage_is_noticed():
    data = os.urandom(2 * age.CHUNK + 100)
    good = encrypt(data)
    start = good.index(b"\n--- ") + 49
    chunk = age.CHUNK + 16
    cut = [good[:-1], good[: start + 16 + chunk], good[: start + 16 + 2 * chunk], good[:start]]
    first, second = good[start + 16 :][:chunk], good[start + 16 + chunk :][:chunk]
    swapped = good[: start + 16] + second + first + good[start + 16 + 2 * chunk :]
    flipped = [
        good[:i] + bytes([good[i] ^ 1]) + good[i + 1 :]
        for i in (0, 25, 60, 90, 130, start + 3, start + 100, len(good) - 5)
    ]
    for bad in [*cut, swapped, *flipped, good + b"x", b"", b"hello"]:
        with pytest.raises(age.AgeError):
            decrypt(bad)


def test_too_expensive_file_is_refused():
    bad = encrypt(b"x").replace(b" 10\n", b" 30\n", 1)
    with pytest.raises(age.AgeError, match="work factor"):
        decrypt(bad)

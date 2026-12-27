from rpbx.auth.passwords import (
    DUMMY_HASH,
    generate_password,
    hash_password,
    needs_rehash,
    verify_password,
)
from rpbx.cli import build_parser
from rpbx.setup import USERNAME_RE


def test_hash_and_verify():
    h = hash_password("correct horse battery staple")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "correct horse battery staple")
    assert not verify_password(h, "wrong")
    assert not needs_rehash(h)


def test_verify_rejects_garbage_hash():
    assert not verify_password("not-a-hash", "x")
    assert not verify_password(DUMMY_HASH, "")


def test_generated_passwords_are_strong_and_unique():
    pws = {generate_password() for _ in range(50)}
    assert len(pws) == 50
    assert all(len(p) == 24 and p.isalnum() for p in pws)


def test_username_rule():
    assert USERNAME_RE.match("admin")
    assert USERNAME_RE.match("ali.rezaei")
    assert not USERNAME_RE.match("ab")
    assert not USERNAME_RE.match("Admin")
    assert not USERNAME_RE.match("-admin")


def test_cli_parser_requires_valid_role():
    args = build_parser().parse_args(["create-user", "ali", "--role", "operator"])
    assert args.role == "operator"

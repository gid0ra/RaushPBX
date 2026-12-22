"""Trunk validation rules (no database)."""

import pytest

from rpbx import trunks
from rpbx.errors import AppError


def code(fn, *args):
    with pytest.raises(AppError) as exc:
        fn(*args)
    return exc.value.code


@pytest.mark.parametrize("name", ["prov1", "main-sip", "a_b", "x1"])
def test_valid_names(name):
    assert trunks.validate_name(name) == name


@pytest.mark.parametrize("name", ["1prov", "a", "with space", "semi;colon", "x" * 33, "ÄBC"])
def test_invalid_names(name):
    assert code(trunks.validate_name, name) == "trunk.invalid_name"


def test_name_is_lowercased():
    assert trunks.validate_name(" Prov1 ") == "prov1"


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("sip.example.net", "sip.example.net"),
        ("SIP.Example.NET.", "sip.example.net"),
        ("203.0.113.10", "203.0.113.10"),
        ("localhost", "localhost"),
    ],
)
def test_valid_hosts(host, expected):
    assert trunks.validate_host(host) == expected


@pytest.mark.parametrize(
    "host",
    [
        "",
        "sip example.net",
        "sip.example.net;transport=tcp",
        "-bad.example.net",
        "::1",
        "2001:db8::1",
        "0.0.0.0",
        "224.0.0.1",
        "999.1.1.1",
        "host:5060",
        "a" * 64 + ".net",
    ],
)
def test_invalid_hosts(host):
    assert code(trunks.validate_host, host) == "trunk.invalid_host"


def test_password_rules():
    assert trunks.validate_password("Prov!der#Pass-1") == "Prov!der#Pass-1"
    for bad in ["", "has space", "semi;colon", 'quo"te', "back\\slash", "new\nline", "x" * 129]:
        assert code(trunks.validate_password, bad) == "trunk.invalid_password"


def test_sip_user_rules():
    assert trunks.validate_sip_user(" 2100 ", "username") == "2100"
    assert trunks.validate_sip_user("", "username") is None
    assert trunks.validate_sip_user(None, "username") is None
    assert code(trunks.validate_sip_user, "a b", "username") == "trunk.invalid_username"
    assert code(trunks.validate_sip_user, "a;b", "from_user") == "trunk.invalid_from_user"


def test_codecs():
    assert trunks.validate_codecs(None) == "alaw,ulaw"
    assert trunks.validate_codecs(["G722", "alaw", "g722"]) == "g722,alaw"
    assert code(trunks.validate_codecs, ["speex"]) == "trunk.invalid_codecs"


def test_max_channels():
    assert trunks.validate_max_channels(None) is None
    assert trunks.validate_max_channels(10) == 10
    assert code(trunks.validate_max_channels, 0) == "trunk.invalid_max_channels"


def test_registration_needs_credentials():
    trunks.check_credentials("ip", None, False)
    trunks.check_credentials("registration", "2100", True)
    assert code(trunks.check_credentials, "registration", None, True) == "trunk.missing_credentials"
    assert code(trunks.check_credentials, "registration", "2100", False) == (
        "trunk.missing_credentials"
    )

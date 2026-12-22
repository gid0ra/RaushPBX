"""Trunk and outbound route validation rules (no database)."""

import pytest

from rpbx import routes, trunks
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


# ---------------------------------------------------------------------------- route rules


def test_route_pattern_normalises():
    assert routes.validate_pattern(" 9 ", "0x.", "") == {
        "prefix": "9",
        "match": "0X.",
        "prepend": "",
    }
    assert routes.validate_pattern("", "[1-8]XXXXXXX", "021")["match"] == "[1-8]XXXXXXX"


def test_route_patterns_dedup_and_limits():
    p = {"prefix": "9", "match": "X.", "prepend": ""}
    assert routes.validate_patterns([p, p]) == [p]
    with pytest.raises(AppError):
        routes.validate_patterns([])


def test_route_trunk_list():
    assert routes.validate_trunk_list([" Prov1", "prov2"]) == ["prov1", "prov2"]
    with pytest.raises(AppError):
        routes.validate_trunk_list(["prov1", "prov1"])
    with pytest.raises(AppError):
        routes.validate_trunk_list([])


@pytest.mark.parametrize("value", ["1", "02-155", "+", "abc", "0215555000012345678901"])
def test_caller_id_rejects(value):
    with pytest.raises(AppError):
        routes.validate_caller_id(value, "x.invalid_caller_id")


def test_caller_id_empty_means_unset():
    assert routes.validate_caller_id("", "x") is None
    assert routes.validate_caller_id(" +982155550000 ", "x") == "+982155550000"


def test_call_permission():
    assert routes.validate_permission(" International ") == "international"
    with pytest.raises(AppError):
        routes.validate_permission("all")


def test_max_outbound():
    assert routes.validate_max_outbound(None) is None
    assert routes.validate_max_outbound(30) == 30
    with pytest.raises(AppError):
        routes.validate_max_outbound(0)

"""Rules for the web page password of desk phones (no database)."""

import pytest

from rpbx import web_password
from rpbx.errors import AppError


def _ok(vendor, password):
    return web_password.accepted(password, web_password.RULES[vendor])


def test_rules_per_brand():
    assert _ok("grandstream", "abc123") and not _ok("grandstream", "abc12")
    assert _ok("grandstream", "a" * 25) and not _ok("grandstream", "a" * 26)
    assert _ok("yealink", "Abcdef12") and not _ok("yealink", "Abcde12")
    assert _ok("yealink", "Aa1" * 10 + "Aa") and not _ok("yealink", "Aa1" * 11)
    assert _ok("yealink", "Abbb111c") and not _ok("yealink", "Abbbb11c")
    assert _ok("cisco-mpp", "Aa1" * 42 + "A") and not _ok("cisco-mpp", "Aa1" * 42 + "Aa")
    for vendor in ("yealink", "cisco-mpp"):
        assert not _ok(vendor, "abcdef12") and _ok(vendor, "abcdef-12")
    for vendor in web_password.RULES:
        for bad in ("Abc def-12", "Abcdef-12\n", "Abcdef-12\t", "Abcdéf-12", "Abcdef-۱۲"):
            assert not _ok(vendor, bad), (vendor, bad)
    assert not _ok("yealink", "Abc:def12") and not _ok("yealink", "Abc#def12")


def test_generated_passwords_fit_every_brand():
    made = {web_password.generate() for _ in range(300)}
    assert len(made) == 300
    for password in made:
        web_password.validate(password, web_password.RULES)


def test_refusal_does_not_repeat_the_password():
    with pytest.raises(AppError) as error:
        web_password.validate("bad pass", ["yealink"])
    assert error.value.code == "phone.invalid_web_password" and "bad pass" not in str(error.value)
    with pytest.raises(AppError) as error:
        web_password.validate("Abcdef-12", ["cisco-79xx"])
    assert error.value.code == "phone.no_web_password"

import pytest

from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.extensions import (
    new_sip_password,
    trivial_pin,
    validate_display_name,
    validate_number,
    validate_sip_password,
)

KEY = "k" * 40


def test_secretbox_roundtrip_and_wrong_key():
    token = SecretBox(KEY).encrypt("Abc123secretPASSWORD")
    assert "Abc123" not in token
    assert SecretBox(KEY).decrypt(token) == "Abc123secretPASSWORD"
    with pytest.raises(ValueError, match="cannot decrypt"):
        SecretBox("x" * 40).decrypt(token)


def test_secretbox_requires_long_key():
    with pytest.raises(ValueError):
        SecretBox("short")


@pytest.mark.parametrize("number", ["1000", "1500", "1999"])
def test_numbers_in_range(number):
    assert validate_number(number, 1000, 1999) == number


@pytest.mark.parametrize(
    ("number", "code"),
    [
        ("999", "extension.out_of_range"),
        ("2000", "extension.out_of_range"),
        ("0123", "extension.invalid_number"),
        ("10a1", "extension.invalid_number"),
        ("\u0661\u0660\u0660\u0661", "extension.invalid_number"),  # Arabic-Indic digits
        ("\u06f1\u06f0\u06f0\u06f1", "extension.invalid_number"),  # Persian digits
        ("", "extension.invalid_number"),
    ],
)
def test_bad_numbers(number, code):
    with pytest.raises(AppError) as err:
        validate_number(number, 1000, 1999)
    assert err.value.code == code


def test_display_name_normalised_and_persian_allowed():
    assert validate_display_name("  پذیرش   طبقه ۲ ") == "پذیرش طبقه ۲"
    assert validate_display_name("two\nlines") == "two lines"


@pytest.mark.parametrize(
    "name", ["", 'Bad "quote"', "a<b", "x;y", "back\\slash", "bell\x07", "x" * 65]
)
def test_bad_display_names(name):
    with pytest.raises(AppError) as err:
        validate_display_name(name)
    assert err.value.code == "extension.invalid_name"


@pytest.mark.parametrize(
    "pw", ["short1", "a" * 20, "1" * 20, "has space 12345678", 'quote"12345678901', "x" * 65 + "1"]
)
def test_weak_sip_passwords(pw):
    with pytest.raises(AppError) as err:
        validate_sip_password(pw)
    assert err.value.code == "extension.weak_password"


def test_generated_sip_passwords_pass_validation():
    for _ in range(200):
        validate_sip_password(new_sip_password())


@pytest.mark.parametrize(
    ("pin", "trivial"),
    [
        ("1010", True),  # the extension number
        ("0000", True),
        ("1234", True),
        ("4321", True),
        ("67890", False),  # 9 -> 0 is not a step of 1
        ("5718", False),
        ("1122", False),
        ("135790", False),
    ],
)
def test_trivial_voicemail_pin(pin, trivial):
    assert trivial_pin(pin, "1010") is trivial

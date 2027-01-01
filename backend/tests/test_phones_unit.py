"""Phone checks that need no database."""

import pytest

from rpbx import phones
from rpbx.asterisk.apply import _fixed_port
from rpbx.errors import AppError
from rpbx.models import Phone


@pytest.mark.parametrize(
    "raw",
    [
        "00:15:65:AB:CD:EF",
        "00-15-65-ab-cd-ef",
        "0015.65ab.cdef",
        "001565abcdef",
        " 00 15 65 AB CD EF ",
    ],
)
def test_normalize_mac(raw):
    assert phones.normalize_mac(raw) == "001565abcdef"
    assert phones.format_mac("001565abcdef") == "00:15:65:AB:CD:EF"


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "00:15:65:AB:CD",
        "00:15:65:AB:CD:EG",
        "000000000000",
        "ffffffffffff",
        "01:00:5e:00:00:01",
    ],
)
def test_invalid_mac(raw):
    with pytest.raises(AppError) as exc:
        phones.normalize_mac(raw)
    assert exc.value.code == "phone.invalid_mac"


def test_vendor_model_label():
    assert phones.validate_vendor(" Yealink ") == "yealink"
    assert phones.validate_vendor("cisco-mpp") == "cisco-mpp"
    with pytest.raises(AppError):
        phones.validate_vendor("polycom")
    assert phones.validate_model("  T54W ") == "T54W"
    assert phones.validate_model("") == ""
    assert phones.validate_model("CP-8841-3PCC") == "CP-8841-3PCC"
    with pytest.raises(AppError):
        phones.validate_model("<script>")
    assert phones.validate_label("Reception  desk") == "Reception desk"
    with pytest.raises(AppError):
        phones.validate_label('a"b')


def test_cisco_79xx_change_needs_apply():
    from rpbx.api.phones import _needs_apply

    assert _needs_apply(None, ("cisco-79xx", ["1001"]))
    assert not _needs_apply(None, ("cisco-79xx", []))
    assert not _needs_apply(None, ("yealink", ["1001"]))
    assert _needs_apply(("cisco-79xx", ["1001"]), ("yealink", ["1001"]))
    assert _needs_apply(("yealink", ["1001"]), ("cisco-79xx", ["1001"]))
    assert _needs_apply(("cisco-79xx", ["1001"]), ("cisco-79xx", ["1002"]))
    assert not _needs_apply(("cisco-79xx", ["1001"]), ("cisco-79xx", ["1001"]))
    assert _needs_apply(("cisco-79xx", ["1001"]), None)


def test_accounts_by_model():
    for vendor, model, most in (
        ("grandstream", "GXP1625", 2),
        ("grandstream", "Grandstream gxp 1625", 2),
        ("grandstream", "GXP1610", 1),
        ("grandstream", "", 1),
        ("yealink", "GXP1625", 1),
        ("cisco-79xx", "CP-7940G", 2),
        ("cisco-79xx", "7960", 1),
        ("cisco-79xx", "17940", 1),
    ):
        assert phones.max_accounts(vendor, model) == most, model
    phones.check_accounts("grandstream", "GXP1625", ["1001", "1002"])
    phones.check_accounts("yealink", "", ["1001", None])
    for numbers, code in (
        (["1001", "1001"], "phone.extension_twice"),
        (["1001", "1002", "1003"], "phone.too_many_accounts"),
        ([None, None, "1003"], "phone.too_many_accounts"),
    ):
        with pytest.raises(AppError) as exc:
            phones.check_accounts("grandstream", "GXP1625", numbers)
        assert exc.value.code == code


def test_accounts_of_a_phone():
    phone = Phone(mac="c074ad000001", vendor="grandstream", extension="1001")
    assert phone.by_position == ["1001"] and phone.numbers == ["1001"]
    phone.set_accounts(["1001", "1002"])
    phone.extension = "1003"  # account 2 stays
    assert phone.by_position == ["1003", "1002"]
    phone.extension = None
    assert phone.by_position == [None, "1002"] and phone.numbers == ["1002"]
    phone.prov_given_accounts = [1, 2]
    assert phones.off_accounts(phone) == (1,)
    phone.set_accounts(["1002", None])
    assert phone.extension == "1002" and phone.by_position == ["1002"]
    assert phones.off_accounts(phone) == (2,)
    phone.set_accounts([])
    assert phone.extension is None and phone.by_position == []
    for numbers in ([], ["1001"], ["1001", "1002"], [None, "1002"], ["1001", None, "1003"]):
        more = phones.split_more(phones.more_extensions(numbers))
        assert more == numbers[1:]


def test_fixed_port_stays_until_the_phone_has_fetched():
    def phone(mac, vendor, extension, fetched=None):
        return Phone(mac=mac, vendor=vendor, extension=extension, prov_fetched_extensions=fetched)

    moved = phone("001ebe000001", "cisco-79xx", "1002", ["1001"])
    other = phone("c074ad000001", "grandstream", "1003", ["1004"])
    assert _fixed_port([moved, other]) == {"1001", "1002"}
    # The old extension belongs to another phone now.
    other.extension = "1001"
    assert _fixed_port([moved, other]) == {"1002"}
    moved.prov_fetched_extensions = ["1002"]
    assert _fixed_port([moved]) == {"1002"}

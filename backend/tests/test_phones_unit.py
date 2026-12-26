"""Phone checks that need no database."""

import pytest

from rpbx import phones
from rpbx.errors import AppError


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

    assert _needs_apply(None, ("cisco-79xx", "1001"))
    assert not _needs_apply(None, ("cisco-79xx", None))
    assert not _needs_apply(None, ("yealink", "1001"))
    assert _needs_apply(("cisco-79xx", "1001"), ("yealink", "1001"))
    assert _needs_apply(("yealink", "1001"), ("cisco-79xx", "1001"))
    assert _needs_apply(("cisco-79xx", "1001"), ("cisco-79xx", "1002"))
    assert not _needs_apply(("cisco-79xx", "1001"), ("cisco-79xx", "1001"))
    assert _needs_apply(("cisco-79xx", "1001"), None)

"""Call records helpers without a database."""

import pytest

from rpbx import call_records as cr


@pytest.mark.parametrize(
    ("path", "steps"),
    [
        (None, ()),
        ("", ()),
        ("2000", (cr.MenuStep("2000", ()),)),
        ("2000:1", (cr.MenuStep("2000", ("1",)),)),
        (
            "2000:9:1/2001:-",
            (cr.MenuStep("2000", ("9", "1")), cr.MenuStep("2001", ("-",))),
        ),
        ("2000:*/2001:#", (cr.MenuStep("2000", ("*",)), cr.MenuStep("2001", ("#",)))),
        # Anything else is left out, never shown as a step.
        ("2000:12/x/2001", (cr.MenuStep("2001", ()),)),
    ],
)
def test_parse_menu_path(path, steps):
    assert cr.parse_menu_path(path) == steps

"""Validation patterns accept no trailing newline ("$" would match before it)."""

import pytest

from rpbx import cdr, extensions, menus, routes, setup, sounds, trunks

PATTERNS = [
    (cdr._PASSWORD_RE, "A" * 16),
    (setup.USERNAME_RE, "admin"),
    (extensions.SIP_PASSWORD_RE, "Abcdefghijklmnop1"),
    (menus._DIGITS_RE, "2000"),
    (routes.NAME_RE, "outside"),
    (routes.PREFIX_RE, "9"),
    (routes.MATCH_RE, "X."),
    (routes.PREPEND_RE, "0"),
    (routes.CALLER_ID_RE, "02155550000"),
    (routes.DID_RE, "02155550000"),
]


@pytest.mark.parametrize(("pattern", "good"), PATTERNS)
def test_no_trailing_newline(pattern, good):
    assert pattern.match(good)
    assert not pattern.match(good + "\n")


def test_all_anchored_patterns_end_with_z():
    for module in (cdr, extensions, menus, routes, setup, sounds, trunks):
        for value in vars(module).values():
            pattern = getattr(value, "pattern", None)
            if isinstance(pattern, str) and pattern.startswith("^"):
                assert pattern.endswith("\\Z"), pattern

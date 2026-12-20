import json
from pathlib import Path

import pytest

from check_i18n import check

REPO_LOCALES = Path(__file__).resolve().parents[2] / "frontend" / "locales"


def write(dir_: Path, lang: str, data: dict) -> None:
    (dir_ / f"{lang}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_repository_locales_are_in_sync():
    assert check(REPO_LOCALES) == []


def test_matching_locales_pass(tmp_path):
    write(tmp_path, "en", {"a": "A", "b": {"c": "C"}})
    write(tmp_path, "fa", {"a": "الف", "b": {"c": "ج"}})
    assert check(tmp_path) == []


def test_missing_key_fails(tmp_path):
    write(tmp_path, "en", {"a": "A", "b": "B"})
    write(tmp_path, "fa", {"a": "الف"})
    assert check(tmp_path) == ["fa.json: missing key 'b'"]


def test_extra_key_fails(tmp_path):
    write(tmp_path, "en", {"a": "A"})
    write(tmp_path, "fa", {"a": "الف", "z": "ز"})
    assert check(tmp_path) == ["fa.json: extra key 'z' not in en.json"]


@pytest.mark.parametrize("bad", ["", "   ", 3, None])
def test_empty_or_non_string_value_fails(tmp_path, bad):
    write(tmp_path, "en", {"a": "A"})
    write(tmp_path, "fa", {"a": bad})
    assert check(tmp_path) == ["fa.json: empty or non-string value for 'a'"]


def test_missing_base_locale_fails(tmp_path):
    write(tmp_path, "fa", {"a": "الف"})
    assert check(tmp_path)[0].startswith("missing base locale file")

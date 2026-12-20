#!/usr/bin/env python3
"""Check that every locale file has exactly the same translation keys as the base locale (en).

Usage: check_i18n.py [LOCALES_DIR]   (default: frontend/locales)
Exit code 0 = OK, 1 = problems found (printed to stderr).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE_LANG = "en"


def flatten(data: dict, prefix: str = "") -> dict[str, object]:
    """Flatten nested dicts into dotted keys, so nested and flat locale files both work."""
    out: dict[str, object] = {}
    for key, value in data.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(flatten(value, full))
        else:
            out[full] = value
    return out


def check(locales_dir: Path) -> list[str]:
    errors: list[str] = []
    base_file = locales_dir / f"{BASE_LANG}.json"
    if not base_file.is_file():
        return [f"missing base locale file: {base_file}"]

    locales: dict[str, dict[str, object]] = {}
    for path in sorted(locales_dir.glob("*.json")):
        try:
            locales[path.stem] = flatten(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, AttributeError) as exc:
            errors.append(f"{path.name}: invalid JSON object ({exc})")

    base = locales.get(BASE_LANG, {})
    for lang, keys in locales.items():
        for key, value in keys.items():
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{lang}.json: empty or non-string value for '{key}'")
        if lang == BASE_LANG:
            continue
        for key in sorted(base.keys() - keys.keys()):
            errors.append(f"{lang}.json: missing key '{key}'")
        for key in sorted(keys.keys() - base.keys()):
            errors.append(f"{lang}.json: extra key '{key}' not in {BASE_LANG}.json")
    return errors


def main(argv: list[str]) -> int:
    locales_dir = Path(argv[1]) if len(argv) > 1 else Path("frontend/locales")
    errors = check(locales_dir)
    for err in errors:
        print(f"i18n: {err}", file=sys.stderr)
    if not errors:
        print(f"i18n: OK ({locales_dir})")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

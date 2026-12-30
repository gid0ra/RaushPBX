"""Every package the API needs has a licence that fits a program under AGPL-3.0-or-later."""

import re
from importlib.metadata import PackageNotFoundError, distribution

# asyncssh: "EPL-2.0 OR GPL-2.0-or-later"; the GPL is the one that fits.
FINE = re.compile(
    r"\b(MIT|MIT-0|BSD|0BSD|BSD-[23]-Clause|ISC|Apache-2\.0|Apache|PSF-2\.0|GPL-2\.0-or-later)\b"
)


def _needed() -> set[str]:
    found: set[str] = set()
    todo = ["rpbx", "uvicorn[standard]", "sqlalchemy[asyncio]"]
    while todo:
        name, extras = re.match(r"([\w.-]+)(?:\[([^]]*)\])?", todo.pop()).groups()
        try:
            requires = distribution(name).requires or []
        except PackageNotFoundError:  # only for another system or Python
            continue
        if name in found and not extras:
            continue
        found.add(name)
        for line in requires:
            extra = re.search(r"extra\s*==\s*['\"]([^'\"]+)", line)
            if not extra or extra[1] in (extras or "").split(","):
                todo.append(line)
    return found - {"rpbx"}


def test_licenses():
    needed = _needed()
    assert {"fastapi", "asyncssh", "uvloop"} <= {n.lower() for n in needed}
    unknown = {}
    for name in needed:
        data = distribution(name).metadata
        stated = [c for c in data.get_all("Classifier", []) if c.startswith("License ::")]
        text = data.get("License-Expression") or "; ".join(stated) or data.get("License") or ""
        # "A AND B" needs both to be fine, "A OR B" one of them.
        if not all(FINE.search(part) for part in text.split(" AND ")):
            unknown[name] = text
    assert not unknown, "check these licences before use"

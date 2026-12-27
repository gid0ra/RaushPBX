"""The release version must be the same everywhere. Usage: check_version.py [expected version]"""

import json
import re
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IMAGE = re.compile(r"image: ghcr\.io/gid0ra/raushpbx-(\w+):\$\{RPBX_VERSION:-([^}]+)\}")


def versions(repo: Path = REPO) -> dict[str, str]:
    found = {
        "backend/pyproject.toml": tomllib.loads(
            (repo / "backend/pyproject.toml").read_text(encoding="utf-8")
        )["project"]["version"],
        "frontend/package.json": json.loads(
            (repo / "frontend/package.json").read_text(encoding="utf-8")
        )["version"],
    }
    compose = (repo / "deploy/docker-compose.yml").read_text(encoding="utf-8")
    for number, (name, version) in enumerate(IMAGE.findall(compose)):
        found[f"deploy/docker-compose.yml image {number + 1} ({name})"] = version
    return found


def main() -> int:
    found = versions()
    expected = sys.argv[1] if len(sys.argv) > 1 else found["backend/pyproject.toml"]
    wrong = {where: v for where, v in found.items() if v != expected}
    for where, version in wrong.items():
        print(f"{where}: {version}, expected {expected}")
    if not wrong:
        print(f"version {expected}: OK ({len(found)} places)")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())

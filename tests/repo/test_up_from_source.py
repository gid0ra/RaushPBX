"""deploy/up-from-source.sh with a fake docker: Asterisk is never replaced without being asked."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "deploy/up-from-source.sh"

FAKE = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/calls"
echo "$RPBX_SOURCE_URL" > "$FAKE_DIR/source"
case "$*" in
  inspect*) [ "$FAKE_RUNNING" = none ] && exit 1; echo "$FAKE_RUNNING" ;;
  *--dry-run*) echo " Container rpbx_api Recreate "; printf '%b' "$FAKE_PLAN" ;;
  exec*) [ -n "$FAKE_CHANNELS" ] || exit 1; echo "$FAKE_CHANNELS active channels" ;;
esac
"""

UNCHANGED = " Container rpbx_asterisk Running \\n"
CHANGED = " Container rpbx_asterisk Recreate \\n Container rpbx_asterisk Recreated \\n"


@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs a Linux shell")
@pytest.mark.parametrize(
    ("running", "plan", "channels", "args", "code", "installed"),
    [
        ("true", UNCHANGED, "3", [], 0, True),  # only API and panel: calls go on
        ("true", CHANGED, "0", [], 3, False),
        ("true", "", "0", [], 3, False),  # not in the plan: do not guess
        ("true", CHANGED, "0", ["--restart-asterisk"], 0, True),
        ("true", CHANGED, "1", ["--restart-asterisk"], 4, False),
        ("true", CHANGED, "10", ["--restart-asterisk"], 4, False),
        ("true", CHANGED, "", ["--restart-asterisk"], 4, False),  # Asterisk does not answer
        ("none", CHANGED, "", [], 0, True),  # first installation
        ("true", UNCHANGED, "0", ["--other"], 2, False),
    ],
)
def test_asterisk_is_replaced_only_on_request(
    tmp_path, running, plan, channels, args, code, installed
):
    docker = tmp_path / "docker"
    docker.write_text(FAKE)
    docker.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "FAKE_DIR": str(tmp_path),
        "FAKE_RUNNING": running,
        "FAKE_PLAN": plan,
        "FAKE_CHANNELS": channels,
    }
    done = subprocess.run(
        ["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == code, done.stderr
    calls = tmp_path / "calls"
    lines = calls.read_text().splitlines() if calls.exists() else []
    assert any(c.endswith("up -d --no-build") for c in lines) == installed
    if calls.exists():  # the link in the panel (AGPL)
        assert "https://github.com/gid0ra/RaushPBX/tree/" in (tmp_path / "source").read_text()

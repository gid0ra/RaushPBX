"""deploy/gen-secrets.sh and the defaults in .env.example."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "deploy").mkdir()
    shutil.copy(ROOT / ".env.example", tmp_path)
    shutil.copy(ROOT / "deploy/gen-secrets.sh", tmp_path / "deploy")
    return tmp_path


def run(repo, *args):
    return subprocess.run(
        ["bash", "deploy/gen-secrets.sh", *args], cwd=repo, capture_output=True, text=True
    )


def env(repo):
    lines = (repo / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_new_install(repo):
    assert run(repo).returncode == 0
    values = env(repo)
    secrets = [v for k, v in values.items() if k.endswith(("_PASSWORD", "_KEY"))]
    assert len(secrets) == 6
    assert all(len(v) == 32 for v in secrets)
    assert len(set(secrets)) == len(secrets)
    assert values["RPBX_LAN_CIDR"] == ""  # must be chosen; compose refuses to start without it
    assert not [k for k in values if "SELFTEST" in k]


def test_selftest_keys_only_when_asked(repo):
    assert run(repo, "--selftest").returncode == 0
    values = env(repo)
    assert len(values["RPBX_SELFTEST_PASSWORD"]) == 32
    assert len(values["RPBX_SELFTEST_OPERATOR_PASSWORD"]) == 32


def test_existing_env_is_kept(repo):
    old = {
        "RPBX_DATA_DIR": "/srv/pbx",
        "RPBX_LAN_CIDR": "10.1.0.0/16",
        "RPBX_SECRET_KEY": "k" * 32,
        "RPBX_SELFTEST_PASSWORD": "s" * 32,
    }
    (repo / ".env").write_text("".join(f"{k}={v}\n" for k, v in old.items()))
    assert run(repo).returncode == 0
    values = env(repo)
    assert {k: values[k] for k in old} == old
    before = (repo / ".env").read_text()
    assert run(repo).returncode == 0
    assert (repo / ".env").read_text() == before


def test_unknown_option(repo):
    assert run(repo, "--nonsense").returncode == 2
    assert not (repo / ".env").exists()

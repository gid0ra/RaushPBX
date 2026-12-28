"""Release signatures and key replacement, with real minisign and throw-away keys."""

import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "deploy/release"))

import maintain  # noqa: E402
import trust  # noqa: E402

needs_minisign = pytest.mark.skipif(not shutil.which("minisign"), reason="minisign not installed")
DIGEST = "@sha256:" + "a" * 64
KEY_A, KEY_B = "RWQ" + "A" * 53, "RWQ" + "B" * 53


class Lab:
    """Keys, lists and signatures in a temporary folder (-W: test keys have no pass phrase)."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.lists = folder, folder / "lists"
        self.lists.mkdir()
        self.state = folder / "device" / "keys.json"

    def key(self, name: str) -> str:
        pub = self.folder / f"{name}.pub"
        if not pub.exists():
            subprocess.run(
                ["minisign", "-G", "-W", "-p", str(pub), "-s", str(self.folder / f"{name}.key")],
                check=True, capture_output=True,
            )  # fmt: skip
        return maintain.public_key(pub)

    def sign(self, path: Path, signer: str) -> Path:
        self.key(signer)
        subprocess.run(
            ["minisign", "-S", "-W", "-s", str(self.folder / f"{signer}.key"), "-m", str(path)],
            check=True, capture_output=True,
        )  # fmt: skip
        return path

    def key_list(self, number: int, names: list[str], signer: str | None = None) -> Path:
        path = self.lists / f"keys-{number}.json"
        path.write_bytes(maintain.make_keys(number, {n: self.key(n) for n in names}))
        return self.sign(path, signer) if signer else path

    def manifest(self, signer: str, version: str = "0.8.0") -> Path:
        path = self.folder / "manifest.json"
        path.write_bytes(manifest_bytes(version))
        return self.sign(path, signer)

    def verify(self, manifest: Path, version: str = "0.8.0", *args: object) -> int:
        return self.run("verify", "--manifest", manifest, "--version", version, *args)

    def run(self, command: str, *args: object) -> int:
        return trust.main([command, "--state", str(self.state), *map(str, args)])

    def update_keys(self) -> int:
        return self.run("keys", "--keys", self.lists)

    def number(self) -> int:
        return trust.load(self.state)["number"]


def manifest_bytes(version: str = "0.8.0") -> bytes:
    images = "\n".join(
        f"ghcr.io/gid0ra/raushpbx-{n}:{version}{DIGEST}" for n in ("api", "asterisk", "web")
    )
    compose = f"    image: postgres:17-alpine{DIGEST}\n    image: redis:8-alpine{DIGEST}\n"
    return maintain.make_manifest(version, images, compose, b"bundle")


@pytest.fixture
def lab(tmp_path):
    lab = Lab(tmp_path)
    lab.key_list(1, ["primary", "spare"])
    assert lab.run("init", "--keys", lab.lists) == 0
    return lab


@needs_minisign
@pytest.mark.parametrize("signer", ["primary", "spare"])
def test_both_keys_are_accepted(lab, signer, capsys):
    manifest = lab.manifest(signer)
    capsys.readouterr()
    assert lab.verify(manifest) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["images"]["redis"] == f"redis:8-alpine{DIGEST}"
    assert f"signed by {signer}" in err
    assert lab.verify(manifest, "0.8.1") == 1


@needs_minisign
def test_changed_or_foreign_manifest_is_refused(lab):
    manifest = lab.manifest("primary")
    good = manifest.read_bytes()
    manifest.write_bytes(good.replace(b"a" * 64, b"b" * 64, 1))
    assert lab.verify(manifest) == 1
    lab.manifest("stranger")
    assert lab.verify(manifest) == 1
    manifest.with_name("manifest.json.minisig").write_text("nonsense")
    assert lab.verify(manifest) == 1
    manifest.with_name("manifest.json.minisig").unlink()
    assert lab.verify(manifest) == 1


@needs_minisign
def test_older_release_is_refused(lab):
    manifest = lab.manifest("primary", "0.9.0")
    assert lab.verify(manifest, "0.9.0", "--installed", "0.8.3") == 0
    assert lab.verify(manifest, "0.9.0", "--installed", "0.9.0") == 0
    assert lab.verify(manifest, "0.9.0", "--installed", "0.10.0") == 1
    assert lab.verify(manifest, "0.9.0", "--installed", "newest") == 1


@needs_minisign
def test_a_signed_key_list_is_not_a_manifest(lab):
    # Every signature is from a trusted key, but the file is of the other kind.
    path = lab.key_list(2, ["primary", "spare", "third"], "primary")
    assert lab.verify(path) == 1
    shutil.copy(lab.manifest("primary"), path)
    shutil.copy(lab.folder / "manifest.json.minisig", str(path) + ".minisig")
    assert lab.update_keys() == 1 and lab.number() == 1


@needs_minisign
def test_replacement_signed_by_the_spare_revokes_the_primary(lab):
    lab.key_list(2, ["spare", "new"], "spare")
    assert lab.update_keys() == 0 and lab.number() == 2
    assert lab.verify(lab.manifest("primary")) == 1
    assert lab.verify(lab.manifest("spare")) == 0
    assert lab.verify(lab.manifest("new")) == 0
    # The revoked key cannot bring itself back.
    lab.key_list(3, ["primary", "new"], "primary")
    assert lab.update_keys() == 1 and lab.number() == 2


@needs_minisign
def test_older_equal_or_skipped_numbers_are_refused(lab):
    lab.key_list(2, ["spare", "new"], "spare")
    assert lab.update_keys() == 0
    assert lab.update_keys() == 0 and lab.number() == 2  # nothing newer: nothing to do
    current = trust.load(lab.state)
    for number in (1, 2, 4):
        path = lab.key_list(number, ["spare", "other"], "spare")
        signature = Path(str(path) + ".minisig").read_bytes()
        with pytest.raises(trust.TrustError):
            trust.next_keys(current, path.read_bytes(), signature)
    assert lab.update_keys() == 1 and lab.number() == 2  # list 3 is missing


@needs_minisign
def test_device_several_lists_behind(lab):
    lab.key_list(2, ["spare", "second"], "spare")
    lab.key_list(3, ["second", "third"], "second")
    lab.key_list(4, ["third", "fourth"], "third")
    assert lab.update_keys() == 0 and lab.number() == 4
    assert lab.verify(lab.manifest("fourth")) == 0
    assert lab.verify(lab.manifest("spare")) == 1


@needs_minisign
def test_a_bad_list_on_the_way_changes_nothing(lab):
    lab.key_list(2, ["spare", "second"], "spare")
    lab.key_list(3, ["second", "third"], "stranger")
    assert lab.update_keys() == 1 and lab.number() == 1


@needs_minisign
def test_init_never_replaces_a_list(lab):
    lab.key_list(2, ["stranger", "other"], "stranger")
    assert lab.run("init", "--keys", lab.lists) == 1 and lab.number() == 1


@pytest.mark.parametrize(
    "change",
    [
        {"type": "raushpbx-release"},
        {"format": 2},
        {"number": 0},
        {"number": True},
        {"keys": {"only": KEY_A}},
        {"keys": {"a": KEY_A, "b": KEY_A}},
        {"keys": {"a": KEY_A, "b": "short"}},
        # SLH-DSA, the default of minisign 2: devices could not check its signatures.
        {"keys": {"a": KEY_A, "b": "U0y" + "A" * 53}},
    ],
)
def test_bad_key_lists(change):
    good = json.loads(maintain.make_keys(1, {"a": KEY_A, "b": KEY_B}))
    with pytest.raises(trust.TrustError):
        trust.parse_keys(json.dumps(good | change).encode())


def test_manifest_needs_every_image_with_a_digest():
    good = json.loads(manifest_bytes())
    for images in (
        {k: v for k, v in good["images"].items() if k != "redis"},
        good["images"] | {"extra": f"x:1{DIGEST}"},
        good["images"] | {"redis": "redis:8-alpine"},
    ):
        with pytest.raises(trust.TrustError):
            trust.parse_manifest(json.dumps(good | {"images": images}).encode())
    with pytest.raises(trust.TrustError):
        maintain.make_manifest("0.8.1", f"ghcr.io/gid0ra/raushpbx-api:0.8.0{DIGEST}", "", b"")


def test_compose_pins_the_database_images():
    compose = maintain.COMPOSE.read_text(encoding="utf-8")
    images = "\n".join(
        f"ghcr.io/gid0ra/raushpbx-{n}:1.2.3{DIGEST}" for n in ("api", "asterisk", "web")
    )
    maintain.make_manifest("1.2.3", images, compose, b"bundle")


def test_bundle_is_what_was_committed(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t",
                        *args], check=True, capture_output=True)  # fmt: skip

    git("init")
    (tmp_path / "deploy").mkdir()
    for name in ("deploy/a.sh", ".env.example", "other"):
        (tmp_path / name).write_text(name)
    git("add", "-A")
    git("commit", "-m", "one")
    (tmp_path / "deploy/a.sh").write_text("changed")
    data = maintain.make_bundle(tmp_path, "HEAD")
    assert data == maintain.make_bundle(tmp_path, "HEAD")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        assert {m.name for m in tar if m.isfile()} == {"deploy/a.sh", ".env.example"}
        assert tar.extractfile("deploy/a.sh").read() == b"deploy/a.sh"


def test_signing_needs_a_clean_checkout(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t",
                        *args], check=True, capture_output=True)  # fmt: skip

    git("init")
    (tmp_path / "file").write_text("1")
    git("add", "-A")
    git("commit", "-m", "one")
    assert len(maintain.reviewed_commit(tmp_path)) == 40
    (tmp_path / "file").write_text("2")
    with pytest.raises(trust.TrustError):
        maintain.reviewed_commit(tmp_path)


def test_scripts_have_no_way_to_pass_the_pass_phrase():
    for name in ("trust.py", "maintain.py"):
        text = (REPO / "deploy/release" / name).read_text(encoding="utf-8")
        assert "getpass" not in text and "environ" not in text and "input=" not in text

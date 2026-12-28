#!/usr/bin/env python3
"""Which releases a device trusts (runs on the device; needs only Python and minisign).

A release has ``manifest.json`` (the digests of every image and of the deploy files) and ``manifest.json.minisig``. The
device accepts it when the signature is from a key in its key list: at least two public keys,
normally "primary" and "spare".

Keys are replaced with numbered lists, ``keys-<number>.json``. A list counts only when it is the
next number after the device's own and is signed by a key of the device's own list. It replaces
that list, so a key left out is revoked. Every release ships all lists, so a device that is
several releases behind takes them one after the other.

    trust.py init   --state FILE --keys DIR      first installation: take the newest list in DIR
    trust.py keys   --state FILE --keys DIR      take the newer lists in DIR
    trust.py verify --state FILE --manifest FILE --version X.Y.Z
                    [--installed X.Y.Z]      refuses a release older than the installed one
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RELEASE_TYPE = "raushpbx-release"
KEYS_TYPE = "raushpbx-keys"
IMAGES = ("api", "asterisk", "postgres", "redis", "web")
MAX_BYTES = 64 * 1024

# Ed25519 only: minisign 2 makes SLH-DSA keys by default, which minisign 0.12 (Debian 13) on the
# devices cannot check.
_KEY = re.compile(r"RW[QRST][A-Za-z0-9+/]{53}")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
_IMAGE = re.compile(r"[a-z0-9][a-z0-9./_-]*:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}")
_LIST_FILE = re.compile(r"keys-([1-9][0-9]*)\.json")


class TrustError(Exception):
    """Not trusted, or not readable. The message is for the admin."""


# ---------------------------------------------------------------------- contents
def _object(data: bytes, what: str) -> dict:
    if len(data) > MAX_BYTES:
        raise TrustError(f"{what}: too large")
    try:
        value = json.loads(data.decode("utf-8"))
    except ValueError as exc:
        raise TrustError(f"{what}: not valid JSON") from exc
    if not isinstance(value, dict):
        raise TrustError(f"{what}: not a JSON object")
    return value


def parse_keys(data: bytes) -> dict:
    value = _object(data, "key list")
    if value.get("type") != KEYS_TYPE or value.get("format") != 1:
        raise TrustError("key list: unknown type or format")
    number, keys = value.get("number"), value.get("keys")
    if type(number) is not int or number < 1:
        raise TrustError("key list: bad number")
    if not isinstance(keys, dict) or len(keys) < 2:
        raise TrustError("key list: at least two keys are needed")
    for name, key in keys.items():
        if not _NAME.fullmatch(name) or not isinstance(key, str) or not _KEY.fullmatch(key):
            raise TrustError("key list: bad key")
    if len(set(keys.values())) != len(keys):
        raise TrustError("key list: the same key twice")
    return value


def parse_manifest(data: bytes) -> dict:
    value = _object(data, "manifest")
    if value.get("type") != RELEASE_TYPE or value.get("format") != 1:
        raise TrustError("manifest: unknown type or format")
    version, images = value.get("version"), value.get("images")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise TrustError("manifest: bad version")
    if not isinstance(images, dict) or sorted(images) != sorted(IMAGES):
        raise TrustError("manifest: images missing or unknown")
    deploy = value.get("deploy")  # SHA-256 of deploy.tar.gz: compose file, scripts, services
    if not isinstance(deploy, str) or not re.fullmatch(r"[0-9a-f]{64}", deploy):
        raise TrustError("manifest: bad digest of the deploy files")
    for image in images.values():
        if not isinstance(image, str) or not _IMAGE.fullmatch(image):
            raise TrustError("manifest: every image needs a name, a tag and a sha256 digest")
    return value


# ---------------------------------------------------------------------- signatures
def signed_by(data: bytes, signature: bytes, keys: dict[str, str]) -> str:
    """The name of the key that signed ``data``; TrustError when none of them did."""
    with tempfile.TemporaryDirectory(prefix="rpbx-trust-") as folder:
        # Copies, so that what is checked is exactly what the caller has read.
        message, sig = Path(folder, "message"), Path(folder, "message.minisig")
        message.write_bytes(data)
        sig.write_bytes(signature)
        for name, key in keys.items():
            try:
                done = subprocess.run(
                    ["minisign", "-V", "-q", "-P", key, "-m", str(message), "-x", str(sig)],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise TrustError(f"minisign could not be run: {exc}") from exc
            if done.returncode == 0:
                return name
    raise TrustError("the signature is not from a trusted key")


def _read(path: Path) -> bytes:
    try:
        with path.open("rb") as file:
            return file.read(MAX_BYTES + 1)
    except OSError as exc:
        raise TrustError(f"cannot read {path}: {exc.strerror}") from exc


def next_keys(current: dict, data: bytes, signature: bytes) -> dict:
    """The list that replaces ``current``."""
    signer = signed_by(data, signature, current["keys"])
    new = parse_keys(data)
    if new["number"] <= current["number"]:
        raise TrustError(f"key list {new['number']} is not newer than {current['number']}")
    if new["number"] != current["number"] + 1:
        raise TrustError(f"key list {current['number'] + 1} is missing")
    print(f"key list {new['number']} accepted, signed by {signer}: {', '.join(new['keys'])}")
    return new


def list_files(folder: Path) -> list[tuple[int, Path]]:
    found = [(int(m[1]), p) for p in folder.iterdir() if (m := _LIST_FILE.fullmatch(p.name))]
    return sorted(found)


def follow(current: dict, folder: Path) -> dict:
    """Take every newer list in ``folder``, one after the other."""
    for number, path in list_files(folder):
        if number > current["number"]:
            signature = _read(path.with_name(path.name + ".minisig"))
            current = next_keys(current, _read(path), signature)
            if current["number"] != number:
                raise TrustError(f"{path.name} says it is list {current['number']}")
    return current


# ---------------------------------------------------------------------- device state
def load(state: Path) -> dict:
    return parse_keys(_read(state))


def save(state: Path, keys: dict) -> None:
    """All or nothing: a power cut leaves the old list or the new one."""
    state.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=state.parent, prefix=".keys-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            json.dump(keys, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.chmod(name, 0o644)
        os.replace(name, state)
    except BaseException:
        os.unlink(name)
        raise


def init(state: Path, folder: Path) -> dict:
    if state.exists():
        raise TrustError(f"{state} exists already; it changes only through signed lists")
    lists = list_files(folder)
    if not lists:
        raise TrustError(f"no key list in {folder}")
    number, path = lists[-1]
    keys = parse_keys(_read(path))
    if keys["number"] != number:
        raise TrustError(f"{path.name} says it is list {keys['number']}")
    save(state, keys)
    return keys


def _numbers(version: str) -> tuple[int, ...]:
    if not _VERSION.fullmatch(version):
        raise TrustError(f"not a version: {version}")
    return tuple(int(part) for part in version.split("."))


def verify(state: Path, manifest: Path, version: str, installed: str | None = None) -> dict:
    data = _read(manifest)
    signer = signed_by(data, _read(manifest.with_name(manifest.name + ".minisig")),
                       load(state)["keys"])  # fmt: skip
    value = parse_manifest(data)
    if value["version"] != version:
        raise TrustError(f"the manifest is for {value['version']}, not for {version}")
    # An old release is signed too: without this, somebody could bring back its known flaws.
    if installed is not None and _numbers(version) < _numbers(installed):
        raise TrustError(f"{version} is older than the installed {installed}")
    print(f"release {value['version']}: signed by {signer}", file=sys.stderr)
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Trusted RaushPBX releases")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "keys", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--state", type=Path, required=True, help="the device's key list")
        if name == "verify":
            p.add_argument("--manifest", type=Path, required=True)
            p.add_argument("--version", required=True, help="the release that is expected")
            p.add_argument("--installed", help="the installed release; an older one is refused")
        else:
            p.add_argument("--keys", type=Path, required=True, help="folder with keys-<n>.json")
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            print(f"key list {init(args.state, args.keys)['number']} installed")
        elif args.command == "keys":
            current = load(args.state)
            new = follow(current, args.keys)
            if new["number"] != current["number"]:
                save(args.state, new)
            print(f"key list {new['number']} in force")
        else:
            value = verify(args.state, args.manifest, args.version, args.installed)
            print(json.dumps(value, indent=2))
    except TrustError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

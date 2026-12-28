#!/usr/bin/env python3
"""Sign releases and key lists (maintainer's own computer only; see docs/release-signing.md).

    maintain.py keys --number N --add NAME=FILE.pub --add NAME=FILE.pub [--sign-with SECRET.key]
    maintain.py sign VERSION --sign-with SECRET.key [--upload]

minisign itself asks for the pass phrase in the terminal. This script never sees it, and there is
no option, variable or file for it.
"""

import argparse
import gzip
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import trust

HERE = Path(__file__).resolve().parent
KEYS = HERE / "keys"
COMPOSE = HERE.parent / "docker-compose.yml"
REPO = "gid0ra/RaushPBX"


def public_key(path: Path) -> str:
    """The key in a minisign .pub file (its second line)."""
    lines = path.read_text(encoding="utf-8").split("\n")
    if len(lines) < 2 or not trust._KEY.fullmatch(lines[1].strip()):
        raise trust.TrustError(f"{path} is not a minisign Ed25519 public key (minisign 2: -G -E)")
    return lines[1].strip()


def make_keys(number: int, keys: dict[str, str]) -> bytes:
    value = {"type": trust.KEYS_TYPE, "format": 1, "number": number, "keys": keys}
    data = (json.dumps(value, indent=2) + "\n").encode()
    trust.parse_keys(data)
    return data


def make_bundle(root: Path, commit: str) -> bytes:
    """deploy.tar.gz: what a device needs besides the images, as it is in the commit."""
    tar = subprocess.run(
        ["git", "-C", str(root), "-c", "core.autocrlf=false", "-c", "core.eol=lf",
         "archive", "--format=tar", commit, "deploy", ".env.example"],
        check=True, capture_output=True,
    ).stdout  # fmt: skip
    return gzip.compress(tar, mtime=0)


def make_manifest(version: str, images_txt: str, compose: str, bundle: bytes) -> bytes:
    """``images_txt`` lists our images (the Images workflow writes it); the digests of
    PostgreSQL and Redis are the ones pinned in the compose file."""
    images: dict[str, str] = {}
    for line in images_txt.split():
        match = re.fullmatch(r"ghcr\.io/gid0ra/raushpbx-(\w+):([^@]+)@sha256:[0-9a-f]{64}", line)
        if not match or match[2] != version or match[1] in images:
            raise trust.TrustError(f"images.txt: unexpected line for {version}: {line}")
        images[match[1]] = line
    for name in ("postgres", "redis"):
        found = re.findall(rf"^\s*image: ({name}:\S+)$", compose, re.M)
        if len(found) != 1:
            raise trust.TrustError(f"compose file: one {name} image expected")
        images[name] = found[0]
    value = {
        "type": trust.RELEASE_TYPE,
        "format": 1,
        "version": version,
        "images": dict(sorted(images.items())),
        "deploy": hashlib.sha256(bundle).hexdigest(),
    }
    data = (json.dumps(value, indent=2) + "\n").encode()
    trust.parse_manifest(data)
    return data


def sign(path: Path, secret: Path, comment: str) -> None:
    # The terminal is passed on as it is: minisign asks there for the pass phrase.
    subprocess.run(
        ["minisign", "-S", "-s", str(secret), "-m", str(path), "-t", comment], check=True
    )


def reviewed_commit(root: Path) -> str:
    """The commit that is checked out. Local changes are refused: the compose file is read here."""

    def git(*args: str) -> str:
        done = subprocess.run(["git", "-C", str(root), *args],
                              check=True, capture_output=True, text=True)  # fmt: skip
        return done.stdout.strip()

    if git("status", "--porcelain"):
        raise trust.TrustError("the checkout has local changes; sign from a clean one")
    return git("rev-parse", "HEAD")


def check_origin(image: str, tag: str, commit: str) -> None:
    """Only what the Images workflow built from this tag and this commit is signed. The commit is
    the one checked out here, because a tag can be moved. images.txt alone proves
    nothing: whoever can write to the release can change it."""
    subprocess.run(
        ["gh", "attestation", "verify", f"oci://{image}", "--repo", REPO,
         "--signer-workflow", f"{REPO}/.github/workflows/images.yml",
         "--source-ref", f"refs/tags/{tag}", "--source-digest", commit,
         "--deny-self-hosted-runners"],
        check=True, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    print(f"built by the Images workflow from {tag} ({commit}): {image}")


def newest_keys() -> dict:
    """The newest list in the repository, after checking the whole chain up to it."""
    lists = trust.list_files(KEYS)
    if not lists or lists[0][0] != 1:
        raise trust.TrustError("no key list 1 in deploy/release/keys")
    return trust.follow(trust.parse_keys(lists[0][1].read_bytes()), KEYS)


def command_keys(args: argparse.Namespace) -> None:
    keys = {}
    for item in args.add:
        name, _, file = item.partition("=")
        keys[name] = public_key(Path(file))
    path = KEYS / f"keys-{args.number}.json"
    if path.exists():
        raise trust.TrustError(f"{path.name} exists already; lists are never changed")
    data = make_keys(args.number, keys)
    if args.number == 1:
        path.write_bytes(data)
    else:
        if args.sign_with is None:
            raise trust.TrustError("only list 1 is without a signature: --sign-with is needed")
        current = newest_keys()
        with tempfile.TemporaryDirectory() as folder:
            draft = Path(folder, path.name)
            draft.write_bytes(data)
            sign(draft, args.sign_with, f"raushpbx key list {args.number}")
            signature = Path(folder, path.name + ".minisig").read_bytes()
        trust.next_keys(current, data, signature)  # as every device will check it
        path.write_bytes(data)
        path.with_name(path.name + ".minisig").write_bytes(signature)
    print(f"written: {path}")


def command_sign(args: argparse.Namespace) -> None:
    keys = newest_keys()
    commit = reviewed_commit(HERE.parents[1])
    tag = f"v{args.version}"
    with tempfile.TemporaryDirectory() as folder:
        gh = ["gh", "release", "--repo", REPO]
        subprocess.run([*gh, "download", tag, "--pattern", "images.txt", "--dir", folder],
                       check=True)  # fmt: skip
        images = Path(folder, "images.txt").read_text(encoding="utf-8")
        bundle = make_bundle(HERE.parents[1], commit)
        data = make_manifest(args.version, images, COMPOSE.read_text(encoding="utf-8"), bundle)
        for name in ("api", "asterisk", "web"):
            check_origin(json.loads(data)["images"][name], tag, commit)
        print(data.decode())
        manifest = Path(folder, "manifest.json")
        manifest.write_bytes(data)
        sign(manifest, args.sign_with, f"raushpbx release {args.version}")
        signature = Path(folder, "manifest.json.minisig")
        print("signed by", trust.signed_by(data, signature.read_bytes(), keys["keys"]))
        if args.upload:
            deploy = Path(folder, "deploy.tar.gz")
            deploy.write_bytes(bundle)
            files = [manifest, signature, deploy]
            for _, path in trust.list_files(KEYS):
                files += [p for p in (path, path.with_name(path.name + ".minisig")) if p.exists()]
            subprocess.run([*gh, "upload", tag, *map(str, files), "--clobber"], check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sign RaushPBX releases")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("keys", help="write the next key list")
    p.add_argument("--number", type=int, required=True)
    p.add_argument("--add", action="append", required=True, metavar="NAME=FILE.pub")
    p.add_argument("--sign-with", type=Path, metavar="SECRET.key")
    p.set_defaults(run=command_keys)
    p = sub.add_parser("sign", help="make and sign the manifest of a release")
    p.add_argument("version", metavar="X.Y.Z")
    p.add_argument("--sign-with", type=Path, required=True, metavar="SECRET.key")
    p.add_argument("--upload", action="store_true", help="add the files to the GitHub release")
    p.set_defaults(run=command_sign)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except trust.TrustError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

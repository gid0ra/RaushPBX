#!/usr/bin/env python3
"""rpbx-update: installs a signed release and goes back by itself when something is wrong.

Runs as root on the host (systemd, rpbx-update.service), apart from rpbx-hostd, which only writes
the panel's request to a file. Needs Python 3, Docker with Compose, and minisign.

    rpbx_update.py run       finish or undo an interrupted update, then do what was requested
    rpbx_update.py check     look for a new release
    rpbx_update.py install X.Y.Z

One update:

    prepare    key lists, manifest and signature, deploy files, every image: all is downloaded and
               checked. Nothing is stopped, so a failure up to here changes nothing.
    switch     the panel stops, the database is copied, the new files and containers come.
    check      for up to five minutes: containers, API, extensions and trunks as before.
    commit     the new release stays; the copies are removed.
    rollback   the files, the database and the containers from before come back.

The step is on the disk before it begins. After a power cut "switch" and "check" are undone,
"commit" and "rollback" are finished; both can be repeated from any point.
"""

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trust

# Keys, the step of a running update and what it downloaded: decides what runs as root, so it is
# not in the data directory, which may belong to somebody else.
STATE = Path("/var/lib/rpbx-update")
CONFIG = Path("/etc/rpbx/update.json")
REPO = "gid0ra/RaushPBX"
SOURCE = {
    "latest": f"https://api.github.com/repos/{REPO}/releases/latest",
    "files": f"https://github.com/{REPO}/releases/download/v{{version}}/{{name}}",
    # The key lists in the protected branch: who can only write releases cannot hold one back.
    "keys": f"https://raw.githubusercontent.com/{REPO}/main/deploy/release/keys/{{name}}",
}
CONTAINERS = ("rpbx_db", "rpbx_redis", "rpbx_asterisk", "rpbx_api", "rpbx_prov", "rpbx_web")
# They use the database; Asterisk goes on during the copy, so calls are not cut there.
PANEL = ("rpbx_web", "rpbx_prov", "rpbx_api")
DATABASE, BEFORE = "rpbx", "rpbx_before_update"
BUNDLE = "deploy.tar.gz"
CHECK_SECONDS = 300
STABLE_SECONDS = 20  # good for that long, not only for a moment
ROOM = 3 << 30  # free disk space for the images, besides the copy of the database
MAX_BUNDLE = 16 << 20
_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
_INSTALLED = re.compile(r"image: ghcr\.io/gid0ra/raushpbx-api:\$\{RPBX_VERSION:-([^}]+)\}")


class Problem(Exception):
    """``code`` is for the panel, the message for the journal."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def log(message: str) -> None:
    print(message, flush=True)


def write(path: Path, text: str, mode: int = 0o600, group: int | None = None) -> None:
    """All or nothing, also after a power cut."""
    part = path.with_name(f".{path.name}.part")
    part.unlink(missing_ok=True)
    with open(part, "x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    if group is not None:
        os.chown(part, 0, group)
    os.chmod(part, mode)
    os.replace(part, path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def only_root(path: Path) -> bool:
    """Scripts from there run as root, so nobody else may be able to change it."""
    path = path.absolute()
    for folder in (path, *path.parents):
        info = folder.lstat()
        others = info.st_mode & (0o002 if info.st_gid == 0 else 0o022)
        if info.st_uid != 0 or others or not stat.S_ISDIR(info.st_mode):
            return False
    return True


def numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


class Host:
    """Everything outside this program; the tests replace it."""

    def run(self, *args: str, timeout: float = 120, cwd: Path | None = None) -> str:
        try:
            done = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  timeout=timeout, cwd=cwd, check=False)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Problem("command_failed", f"{args[0]}: {exc}") from exc
        if done.returncode:
            text = (done.stderr or done.stdout).strip()[-1000:]
            raise Problem("command_failed", f"{' '.join(args[:4])}: {text}")
        return done.stdout

    def fetch(self, url: str, limit: int) -> bytes | None:
        """None when there is no such file."""
        request = urllib.request.Request(url, headers={"User-Agent": "RaushPBX-updater"})
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                data = answer.read(limit + 1)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise Problem("download_failed", f"{url}: HTTP {exc.code}") from exc
        except (OSError, ValueError) as exc:
            raise Problem("download_failed", f"{url}: {exc}") from exc
        if len(data) > limit:
            raise Problem("download_failed", f"{url}: too large")
        return data

    sleep = staticmethod(time.sleep)
    clock = staticmethod(time.monotonic)


class Updater:
    def __init__(self, config: dict[str, Any], host: Host, state: Path = STATE) -> None:
        self.host = host
        self.home = Path(config["home"])  # has .env and deploy/
        self.data = Path(config["data"])
        self.source = SOURCE | config.get("source", {})
        self.state = state
        self.stage = self.state / "stage"
        self.keys = self.state / "trusted-keys.json"
        self.panel = self.data / "hostd"  # read by rpbx-hostd

    # ------------------------------------------------------------------ state
    def _load(self, path: Path) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    @property
    def job(self) -> dict[str, Any]:
        return self._load(self.state / "job.json")

    def _step(self, step: str, **more: Any) -> None:
        job = self.job | {"step": step} | more
        write(self.state / "job.json", json.dumps(job, indent=1))
        self.report(state=step, target=job.get("to"), user=job.get("user"))
        log(f"update to {job.get('to')}: {step}")

    def report(self, **changes: Any) -> None:
        """What the panel shows; rpbx-hostd only passes it on."""
        path = self.panel / "update-status.json"
        status = self._load(path) | changes | {"installed": self.installed()}
        write(path, json.dumps(status, indent=1), 0o640, 2001)

    def installed(self) -> str | None:
        try:
            text = (self.home / "deploy/docker-compose.yml").read_text(encoding="utf-8")
        except OSError:
            return None
        found = _INSTALLED.search(text)
        return found[1] if found and _VERSION.fullmatch(found[1]) else None

    # ------------------------------------------------------------------ small helpers
    def _compose(self, *args: str, home: Path | None = None, timeout: float = 120) -> str:
        home = home or self.home
        return self.host.run(
            "docker", "compose", "-p", "rpbx", "-f", str(home / "deploy/docker-compose.yml"),
            "--env-file", str(home / ".env"), *args, timeout=timeout,
        )  # fmt: skip

    def _sql(self, *statements: str, timeout: float = 120) -> str:
        """In the container, through its Unix socket. Each statement on its own (no transaction)."""
        commands = [part for s in statements for part in ("-c", s)]
        return self.host.run(
            "docker", "exec", "rpbx_db", "psql", "-U", "rpbx", "-p", "5482", "-d", "postgres",
            "-qAt", "-v", "ON_ERROR_STOP=1", *commands, timeout=timeout,
        )  # fmt: skip

    def _databases(self) -> set[str]:
        return set(self._sql("SELECT datname FROM pg_database").split())

    def _health(self) -> dict[str, Any]:
        """Extensions and trunks as Asterisk knows them (rpbx-admin health)."""
        try:
            value = json.loads(self.host.run("docker", "exec", "rpbx_api", "rpbx-admin", "health"))
        except ValueError as exc:
            raise Problem("command_failed", "rpbx-admin health: no JSON") from exc
        return value

    def _containers(self) -> dict[str, dict[str, Any]]:
        found = json.loads(self.host.run("docker", "inspect", *CONTAINERS))
        return {c["Name"].lstrip("/"): c for c in found}

    # ------------------------------------------------------------------ looking for a release
    def check(self) -> None:
        try:
            self._new_keys(self._published_keys)  # a revoked key ends here
            data = self.host.fetch(self.source["latest"], 1 << 20)
            latest, error = None, None
            if data is not None:  # None: no release yet
                value = json.loads(data)
                version = str(value["tag_name"]).removeprefix("v")
                if not _VERSION.fullmatch(version):
                    raise ValueError(version)
                latest = {"version": version, "notes": str(value.get("body") or "")[:20000]}
        except Problem as exc:
            log(f"check: {exc}")
            self.report(checked=time.time(), check_error=exc.code)
            return
        except (ValueError, KeyError, TypeError) as exc:
            log(f"check: unexpected answer: {exc!r}")
            self.report(checked=time.time(), check_error="download_failed")
            return
        self.report(checked=time.time(), check_error=error, latest=latest)

    def auto_check(self) -> None:
        """The daily timer. It connects to GitHub, so only after an admin has agreed (rpbx-hostd
        writes the answer of the panel)."""
        try:
            allowed = json.loads((self.panel / "update-auto-check.json").read_text("utf-8")) is True
        except (OSError, ValueError):
            allowed = False
        if allowed:
            self.check()

    # ------------------------------------------------------------------ one update
    def install(self, version: str, user: str) -> None:
        if not _VERSION.fullmatch(version):
            raise Problem("bad_version", version[:40])
        write(self.state / "job.json", json.dumps(
            {"to": version, "user": user, "from": self.installed(), "step": "prepare"}))
        self.report(error=None, detail=None, started=time.time(), finished=None)
        try:
            self._step("prepare")
            self.prepare(version)
        except Exception as exc:
            self._end("failed", exc)
            return
        try:
            self._step("switch")
            self.switch()
            self._step("check")
            self.wait_good(self.job["baseline"], version, CHECK_SECONDS)
        except Exception as exc:
            self._step("rollback", reason=getattr(exc, "code", "failed"), detail=str(exc)[-1000:])
            self.rollback()
            return
        self._step("commit")
        self.commit()

    def _end(self, state: str, exc: Exception | None = None) -> None:
        """The update is over; nothing is left to finish after a power cut."""
        code = getattr(exc, "code", "failed") if exc else None
        if exc:
            log(f"update {state}: {exc!r}")
        job = self.job
        self.report(
            state=state,
            error=code or job.get("reason"),
            detail=str(exc)[-1000:] if exc else job.get("detail"),
            finished=time.time(),
        )
        (self.state / "job.json").unlink(missing_ok=True)
        shutil.rmtree(self.stage, ignore_errors=True)

    def resume(self) -> None:
        """After a power cut or a stop."""
        step = self.job.get("step")
        if step is None:
            shutil.rmtree(self.stage, ignore_errors=True)  # cut while cleaning up
            return
        log(f"interrupted in the step {step}")
        if step == "prepare":
            self._end("failed", Problem("interrupted"))
        elif step == "commit":
            self.commit()
        else:
            if step != "rollback":
                self._step("rollback", reason="interrupted", detail=None)
            self.rollback()

    # ------------------------------------------------------------------ prepare
    def prepare(self, version: str) -> None:
        installed = self.installed()
        if (self.home / ".git").exists():
            raise Problem("managed_by_git", "this installation is updated with git")
        if not only_root(self.home) or not only_root(self.home / "deploy"):
            raise Problem("not_only_root", f"{self.home} can be changed by others than root")
        if installed is None:
            raise Problem("not_supported", "the installed version is not known")
        if numbers(version) <= numbers(installed):
            raise Problem("not_newer", f"{version} is not newer than {installed}")
        env = (self.home / ".env").read_text(encoding="utf-8")
        if re.search(r"^RPBX_VERSION=\S", env, re.M):
            raise Problem("version_pinned", "RPBX_VERSION in .env fixes the version")
        shutil.rmtree(self.stage, ignore_errors=True)
        self.stage.mkdir(mode=0o700)

        manifest = self._trusted(version)
        new = self.stage / "new"
        self._unpack(version, manifest, new)
        shutil.copy2(self.home / ".env", new / ".env")
        self.host.run("bash", str(new / "deploy/gen-secrets.sh"))  # adds the keys that are new
        self._same_images(new, manifest)
        old = self.stage / "old"
        old.mkdir()
        shutil.copytree(self.home / "deploy", old / "deploy")
        for name in (".env", ".env.example"):
            if (self.home / name).exists():
                shutil.copy2(self.home / name, old / name)

        size = int(self._sql(f"SELECT pg_database_size('{DATABASE}')"))
        if min(shutil.disk_usage(p).free for p in (self.data, self.state)) < ROOM + 2 * size:
            raise Problem("no_space", "not enough free disk space")
        for name, image in manifest["images"].items():
            log(f"pull {image}")
            self.host.run("docker", "pull", "-q", image, timeout=3600)
            if name not in ("postgres", "redis"):  # the compose file has those with their digest
                tagged = image.partition("@")[0]
                self.host.run("docker", "tag", re.sub(r":[^:@/]+@", "@", image), tagged)
        os.sync()
        problems = self._problems({"registered": []}, installed)
        if problems:  # it would be blamed on the new release
            raise Problem("not_healthy", "; ".join(problems))
        baseline = {"registered": self._health()["registered"]}
        self._step("prepare", baseline=baseline)

    def _asset(self, version: str, name: str, limit: int) -> bytes | None:
        return self.host.fetch(self.source["files"].format(version=version, name=name), limit)

    def _needed(self, version: str, name: str, limit: int) -> bytes:
        data = self._asset(version, name, limit)
        if data is None:
            raise Problem("not_signed", f"release {version} has no {name}")
        return data

    def _published_keys(self, name: str) -> bytes | None:
        return self.host.fetch(self.source["keys"].format(name=name), trust.MAX_BYTES)

    def _new_keys(self, get: Callable[[str], bytes | None]) -> None:
        """Take every newer key list there is, one after the other."""
        try:
            current = trust.load(self.keys)
            while (data := get(name := f"keys-{current['number'] + 1}.json")) is not None:
                if (signature := get(f"{name}.minisig")) is None:
                    raise Problem("not_trusted", f"{name} is not signed")
                current = trust.next_keys(current, data, signature)
                trust.save(self.keys, current)
        except trust.TrustError as exc:
            raise Problem("not_trusted", str(exc)) from exc

    def _trusted(self, version: str) -> dict[str, Any]:
        """The manifest, after its signature was checked with the device's own keys."""
        self._new_keys(self._published_keys)
        self._new_keys(lambda name: self._asset(version, name, trust.MAX_BYTES))
        folder = self.stage / "signed"
        folder.mkdir()
        try:
            for name in ("manifest.json", "manifest.json.minisig"):
                (folder / name).write_bytes(self._needed(version, name, trust.MAX_BYTES))
            return trust.verify(self.keys, folder / "manifest.json", version, self.installed())
        except trust.TrustError as exc:
            raise Problem("not_trusted", str(exc)) from exc

    def _unpack(self, version: str, manifest: dict[str, Any], target: Path) -> None:
        data = self._needed(version, BUNDLE, MAX_BUNDLE)
        if hashlib.sha256(data).hexdigest() != manifest["deploy"]:
            raise Problem("not_trusted", f"{BUNDLE} is not the one that was signed")
        target.mkdir()
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                tar.extractall(target, filter="data")
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise Problem("not_trusted", f"{BUNDLE}: {exc}") from exc

    def _same_images(self, new: Path, manifest: dict[str, Any]) -> None:
        """The compose file must use exactly the images that were signed."""
        used = set(self._compose("config", "--images", home=new).split())
        signed = {
            image if name in ("postgres", "redis") else image.partition("@")[0]
            for name, image in manifest["images"].items()
        }
        if used != signed:
            raise Problem("not_trusted", f"images differ from the manifest: {used ^ signed}")
        # Another major version cannot read the data directory.
        major = re.search(r"postgres:(\d+)", manifest["images"]["postgres"])
        now = re.search(r"postgres:(\d+)", self._containers()["rpbx_db"]["Config"]["Image"])
        if not major or not now or major[1] != now[1]:
            raise Problem("not_supported", "the release needs another PostgreSQL version")

    # ------------------------------------------------------------------ switch
    def switch(self) -> None:
        self.host.run("docker", "stop", "-t", "30", *PANEL, timeout=180)
        # The database in use becomes the untouched one from before; its copy is the new one.
        copy = f"{DATABASE}_new"
        self._sql(
            f"DROP DATABASE IF EXISTS {copy} WITH (FORCE)",
            f"DROP DATABASE IF EXISTS {BEFORE} WITH (FORCE)",
            f"ALTER DATABASE {DATABASE} ALLOW_CONNECTIONS false",
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{DATABASE}'",
            f"CREATE DATABASE {copy} TEMPLATE {DATABASE}",
            f"BEGIN; ALTER DATABASE {DATABASE} RENAME TO {BEFORE};"
            f" ALTER DATABASE {copy} RENAME TO {DATABASE}; COMMIT",
            "CHECKPOINT",
            timeout=1800,
        )
        self._put_files(self.stage / "new")
        self.host.run("bash", str(self.home / "deploy/prepare-host.sh"))
        self._compose("up", "-d", "--no-build", "--pull", "never", timeout=600)

    def _put_files(self, source: Path) -> None:
        """Bring deploy/, .env and .env.example of ``source`` into use. Can be repeated."""
        home = self.home
        fresh, gone = home / ".deploy.new", home / ".deploy.old"
        shutil.rmtree(fresh, ignore_errors=True)
        shutil.copytree(source / "deploy", fresh)
        os.sync()
        if (home / "deploy").exists():
            shutil.rmtree(gone, ignore_errors=True)
            os.rename(home / "deploy", gone)
        os.rename(fresh, home / "deploy")
        for name, mode in ((".env", 0o600), (".env.example", 0o644)):
            if (source / name).exists():
                write(home / name, (source / name).read_text(encoding="utf-8"), mode)
        shutil.rmtree(gone, ignore_errors=True)
        os.sync()

    # ------------------------------------------------------------------ check
    def _problems(self, baseline: dict[str, Any], version: str) -> list[str]:
        """Why this is not a working RaushPBX ``version`` (empty: it is one)."""
        try:
            containers = self._containers()
            wanted = json.loads(self._compose("config", "--format", "json"))["services"].values()
            images = {s["container_name"]: s["image"] for s in wanted}
            found = []
            for name in CONTAINERS:
                state = containers[name]["State"]
                health = state.get("Health", {}).get("Status", "healthy")
                if state["Status"] != "running" or health != "healthy":
                    found.append(f"{name} is {state['Status']}, {health}")
                elif containers[name]["Config"]["Image"] != images.get(name):
                    found.append(f"{name} runs {containers[name]['Config']['Image']}")
            if found:
                return found
            health = self._health()
        except (Problem, ValueError, KeyError) as exc:
            return [str(exc)]
        if health["version"] != version:
            found.append(f"the API is version {health['version']}")
        if health["error"]:
            found.append(health["error"])
        if health["missing"]:
            found.append(f"extensions unknown to Asterisk: {health['missing'][:10]}")
        lost = sorted(set(baseline["registered"]) - set(health["registered"]))
        if lost:
            found.append(f"trunks not registered any more: {lost}")
        return found

    def wait_good(self, baseline: dict[str, Any], version: str, seconds: float) -> None:
        end = self.host.clock() + seconds
        good_since, problems = None, []
        while True:
            now = self.host.clock()
            problems = self._problems(baseline, version)
            if problems:
                good_since = None
                if now >= end:
                    raise Problem("check_failed", "; ".join(problems))
            else:
                good_since = now if good_since is None else good_since
                if now - good_since >= STABLE_SECONDS:
                    return
            self.host.sleep(5)

    # ------------------------------------------------------------------ the two ends
    def commit(self) -> None:
        self._sql(f"DROP DATABASE IF EXISTS {BEFORE} WITH (FORCE)")
        job = self.job
        try:
            # Its own newer version, for the next update. This process goes on with the old one.
            self.host.run("bash", str(self.home / "deploy/hostd/install.sh"), "--updated")
            self._old_images({job["to"], job["from"]})
        except Problem as exc:  # the release itself works
            log(f"cleaning up: {exc}")
        self._end("done")

    def _old_images(self, keep: set[str]) -> None:
        for line in self.host.run("docker", "image", "ls", "--format",
                                  "{{.Repository}}:{{.Tag}}").split():  # fmt: skip
            name, _, tag = line.rpartition(":")
            ours = name.startswith("ghcr.io/gid0ra/raushpbx-") and _VERSION.fullmatch(tag)
            if ours and tag not in keep:
                self.host.run("docker", "image", "rm", line)

    def rollback(self) -> None:
        old = self.stage / "old"
        for name in (*PANEL, "rpbx_asterisk"):
            try:
                self.host.run("docker", "stop", "-t", "20", name)
            except Problem as exc:  # it may not exist
                log(f"rollback: {exc}")
        self._put_files(old)
        self._compose("up", "-d", "--no-build", "--pull", "never", "db", timeout=300)
        self._wait_for_database()
        # In this order, so that it can be repeated after a power cut between two statements.
        if BEFORE in self._databases():
            self._sql(
                f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)",
                f"ALTER DATABASE {BEFORE} RENAME TO {DATABASE}",
            )
        self._sql(
            f"ALTER DATABASE {DATABASE} ALLOW_CONNECTIONS true",
            f"DROP DATABASE IF EXISTS {DATABASE}_new WITH (FORCE)",
        )
        self._compose("up", "-d", "--no-build", "--pull", "never", timeout=600)
        try:
            self.wait_good({"registered": []}, self.job["from"], CHECK_SECONDS)
        except Problem as exc:  # everything is as before; more cannot be done here
            log(f"rollback: {exc}")
            self._step("rollback", reason="rollback_unhealthy", detail=str(exc)[-1000:])
        self._end("rolled_back")

    def _wait_for_database(self) -> None:
        for _ in range(60):
            try:
                self._databases()
                return
            except Problem:
                self.host.sleep(2)
        raise Problem("command_failed", "the database does not start")

    # ------------------------------------------------------------------ what the service does
    def run(self) -> None:
        self.resume()
        request = self.panel / "update-request.json"
        wish = self._load(request)
        request.unlink(missing_ok=True)
        if wish.get("action") == "check":
            self.check()
        elif wish.get("action") == "install":
            self.install(str(wish.get("version")), str(wish.get("user")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RaushPBX updates")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run")
    sub.add_parser("check")
    sub.add_parser("auto-check", help="the daily timer: only if it is turned on in the panel")
    sub.add_parser("install").add_argument("version")
    args = parser.parse_args(argv)
    updater = Updater(json.loads(CONFIG.read_text(encoding="utf-8")), Host())
    updater.state.mkdir(mode=0o700, exist_ok=True)
    if not only_root(updater.state):
        print(f"{updater.state} can be changed by others than root", file=sys.stderr)
        return 1
    with open(updater.state / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("an update is running", file=sys.stderr)
            return 1
        try:
            if args.command == "run":
                updater.run()
            else:
                updater.resume()
                if args.command == "check":
                    updater.check()
                elif args.command == "auto-check":
                    updater.auto_check()
                else:
                    updater.install(args.version, "root")
        except Problem as exc:
            print(f"failed: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

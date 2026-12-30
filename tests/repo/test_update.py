"""The updater (deploy/update) against a pretended host: broken releases, and a power cut at every
single step. The real thing runs in the test lab (tests/vmlab)."""

import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "deploy/release"), str(REPO / "deploy/update")]

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs Linux")
if sys.platform != "win32":
    import rpbx_update as update
    import trust

OLD, NEW = "0.8.0", "0.9.0"
SHA = "@sha256:" + "a" * 64
PG = f"postgres:17-alpine{SHA}"


class PowerCut(BaseException):
    pass


def compose(version, postgres=PG):
    ours = "".join(
        f"    image: ghcr.io/gid0ra/raushpbx-{n}:${{RPBX_VERSION:-{version}}}\n"
        for n in ("api", "asterisk", "web")
    )
    return f"{ours}    image: {postgres}\n    image: redis:8{SHA}\n"


def bundle(version, **options):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, text in {
            "deploy/docker-compose.yml": compose(version, **options),
            "deploy/gen-secrets.sh": "",
            "deploy/prepare-host.sh": "",
            ".env.example": f"# {version}\n",
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(text)
            tar.addfile(info, io.BytesIO(text.encode()))
    return out.getvalue()


class FakeHost:
    """Docker, PostgreSQL and the release server. Its state survives a power cut."""

    def __init__(self, folder):
        self.home = folder / "home"
        self.databases = {"rpbx": OLD, "postgres": ""}  # the schema version in each
        self.closed = set()
        self.running = dict.fromkeys(update.CONTAINERS, OLD)
        self.stopped = set()
        self.broken = None  # what is wrong with the new release
        self.trunks = ["trunk-1"]
        self.files = {}
        self.publish(bundle(NEW))
        self.time = 0
        self.cut_at = None  # the power goes off at this event
        self.events = 0
        self.log = []

    def publish(self, data, version=NEW, digest=None):
        images = {
            n: f"ghcr.io/gid0ra/raushpbx-{n}:{version}{SHA}" for n in ("api", "asterisk", "web")
        }
        images |= {"postgres": PG, "redis": f"redis:8{SHA}"}
        manifest = {
            "type": trust.RELEASE_TYPE, "format": 1, "version": version, "images": images,
            "deploy": digest or hashlib.sha256(data).hexdigest(),
        }  # fmt: skip
        self.files = {
            "deploy.tar.gz": data,
            "manifest.json": json.dumps(manifest).encode(),
            "manifest.json.minisig": b"good",
        }

    def event(self, what):
        self.events += 1
        self.log.append(what)
        if self.events == self.cut_at:
            raise PowerCut(what)

    def clock(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds

    def fetch(self, url, limit):
        return self.files.get(url.rpartition("/")[2])

    def version_in(self, home):
        text = (Path(home) / "deploy/docker-compose.yml").read_text()
        return re.search(r"RPBX_VERSION:-([^}]+)", text)[1]

    def run(self, *args, timeout=0, cwd=None):
        self.event(" ".join(args)[:80])  # before the command: it did not happen
        out = self.command(args)
        self.event("after")
        return out

    def command(self, args):
        if args[:2] == ("docker", "stop"):
            self.stopped |= set(args[4:])
        elif args[:2] == ("docker", "inspect"):
            return json.dumps([self.container(n) for n in update.CONTAINERS])
        elif args[:4] == ("docker", "exec", "rpbx_db", "psql"):
            return self.sql([args[i + 1] for i, a in enumerate(args) if a == "-c"])
        elif args[:3] == ("docker", "exec", "rpbx_api"):
            return self.health()
        elif args[:2] == ("docker", "compose"):
            return self.compose(Path(args[5]).parents[1], args[8:])
        return ""

    def container(self, name):
        version = self.running[name]
        bad = self.broken == "unhealthy" and version == NEW and name == "rpbx_web"
        image = {"rpbx_db": PG, "rpbx_redis": f"redis:8{SHA}"}.get(name, f"image-{version}")
        state = {"Status": "exited" if name in self.stopped else "running"}
        state["Health"] = {"Status": "unhealthy" if bad else "healthy"}
        return {"Name": f"/{name}", "Config": {"Image": image}, "State": state}

    def health(self):
        version = self.running["rpbx_api"]
        new = version == NEW
        return json.dumps({
            "version": version, "error": None,
            "missing": ["1001"] if new and self.broken == "extensions" else [],
            "registered": [] if new and self.broken == "trunks" else self.trunks,
        })  # fmt: skip

    def compose(self, home, args):
        version = self.version_in(home)
        if args[:2] == ("config", "--images"):
            text = (home / "deploy/docker-compose.yml").read_text()
            text = re.sub(r"\$\{RPBX_VERSION:-([^}]+)\}", r"\1", text)
            return "\n".join(re.findall(r"image: (\S+)", text))
        if args[0] == "config":
            fixed = {"rpbx_db": PG, "rpbx_redis": f"redis:8{SHA}"}
            return json.dumps({"services": {
                n: {"container_name": n, "image": fixed.get(n, f"image-{version}")}
                for n in update.CONTAINERS
            }})  # fmt: skip
        assert args[0] == "up"
        names = ["rpbx_db"] if args[-1] == "db" else update.CONTAINERS
        for name in names:
            self.running[name] = version
            self.stopped.discard(name)
        if args[-1] != "db":
            if version == NEW and self.broken == "start":
                raise update.Problem("command_failed", "dependency failed to start")
            assert "rpbx" not in self.closed, "the API cannot open the database"
            # An older API never meets a newer database; a newer one migrates it.
            assert self.databases["rpbx"] <= version, "database newer than the program"
            self.databases["rpbx"] = version
        return ""

    def sql(self, statements):
        out = ""
        for s in statements:
            if s.startswith("SELECT datname"):
                out = "\n".join(self.databases)
            elif "pg_database_size" in s:
                out = "1000"
            elif m := re.match(r"DROP DATABASE IF EXISTS (\w+)", s):
                self.databases.pop(m[1], None)
                self.closed.discard(m[1])
            elif m := re.match(r"ALTER DATABASE (\w+) ALLOW_CONNECTIONS (\w+)", s):
                (self.closed.add if m[2] == "false" else self.closed.discard)(m[1])
            elif m := re.match(r"CREATE DATABASE (\w+) TEMPLATE (\w+)", s):
                assert {"rpbx_api", "rpbx_prov"} <= self.stopped and m[2] in self.closed
                assert m[1] not in self.databases
                self.databases[m[1]] = self.databases[m[2]]
            else:
                for a, b in re.findall(r"ALTER DATABASE (\w+) RENAME TO (\w+)", s):
                    assert b not in self.databases
                    self.databases[b] = self.databases.pop(a)
                    if a in self.closed:
                        self.closed.remove(a)
                        self.closed.add(b)
            self.event(f"sql {s[:50]}")
        return out


@pytest.fixture
def host(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "deploy").mkdir(parents=True)
    (tmp_path / "data/hostd").mkdir(parents=True)
    (tmp_path / "state").mkdir()
    (home / "deploy/docker-compose.yml").write_text(compose(OLD))
    (home / ".env").write_text("SECRET=old\n")
    (home / ".env.example").write_text(f"# {OLD}\n")
    keys = {"type": trust.KEYS_TYPE, "format": 1, "number": 1,
            "keys": {"primary": "RWQ" + "A" * 53, "spare": "RWQ" + "B" * 53}}  # fmt: skip
    (tmp_path / "state/trusted-keys.json").write_text(json.dumps(keys))
    fake = FakeHost(tmp_path)

    def signed_by(data, signature, keys):
        if signature != b"good":
            raise trust.TrustError("the signature is not from a trusted key")
        return "primary"

    monkeypatch.setattr(trust, "signed_by", signed_by)
    monkeypatch.setattr(os, "chown", lambda *a, **k: None)
    monkeypatch.setattr(os, "sync", lambda: None)
    monkeypatch.setattr(os, "fsync", lambda fd: None)
    monkeypatch.setattr(update, "ROOM", 0)
    monkeypatch.setattr(update, "only_root", lambda path: True)
    # The power can also go off before and after each change of a file.
    for module, name in ((os, "rename"), (os, "replace"), (shutil, "copytree"), (shutil, "rmtree")):
        real = getattr(module, name)

        def cut(*args, _real=real, _name=name, **options):
            fake.event(f"{_name} {args[0]}")
            done = _real(*args, **options)
            fake.event("after")
            return done

        monkeypatch.setattr(module, name, cut)
    return fake


def updater(host):
    folder = host.home.parent
    config = {"home": str(host.home), "data": str(folder / "data")}
    return update.Updater(config, host, folder / "state")


def status(host):
    return json.loads((host.home.parent / "data/hostd/update-status.json").read_text())


def system(host):
    """The version that is running, after checking that all of it fits together."""
    version = host.version_in(host.home)
    ours = {n for n in update.CONTAINERS if n not in ("rpbx_db", "rpbx_redis")}
    assert {host.running[n] for n in ours} == {version}
    assert not host.stopped and not host.closed
    assert host.databases == {"rpbx": version, "postgres": ""}
    assert (host.home / ".env").read_text() == "SECRET=old\n"
    assert (host.home / ".env.example").read_text() == f"# {version}\n"
    data = host.home.parent / "state"
    assert not (data / "job.json").exists() and not (data / "stage").exists()
    assert sorted(p.name for p in host.home.iterdir()) == [".env", ".env.example", "deploy"]
    return version


def test_update(host):
    updater(host).install(NEW, "nima")
    assert system(host) == NEW
    state = status(host)
    assert (state["state"], state["installed"], state["error"]) == ("done", NEW, None)
    pulls = [i for i, e in enumerate(host.log) if e.startswith("docker pull")]
    assert len(pulls) == 5
    assert max(pulls) < next(i for i, e in enumerate(host.log) if e.startswith("docker stop"))


@pytest.mark.parametrize("broken", ["start", "unhealthy", "extensions", "trunks"])
def test_broken_release_goes_back(host, broken):
    host.broken = broken
    updater(host).install(NEW, "nima")
    assert system(host) == OLD
    state = status(host)
    assert state["state"] == "rolled_back"
    assert state["error"] == ("command_failed" if broken == "start" else "check_failed")


def refused(host, code):
    updater(host).install(NEW, "nima")
    assert system(host) == OLD and status(host)["state"] == "failed"
    assert status(host)["error"] == code
    assert not any(e.startswith("docker stop") for e in host.log)


def test_nothing_stops_for_a_release_that_is_not_right(host):
    good = dict(host.files)
    host.files = good | {"manifest.json.minisig": b"bad"}
    refused(host, "not_trusted")
    host.files = good | {"deploy.tar.gz": good["deploy.tar.gz"] + b"x"}
    refused(host, "not_trusted")
    host.publish(bundle(OLD))  # its compose file uses other images than were signed
    refused(host, "not_trusted")
    host.publish(bundle(NEW, postgres=f"postgres:17-alpine@sha256:{'b' * 64}"))
    refused(host, "not_trusted")
    host.files = {}
    refused(host, "not_signed")


def test_not_for_every_installation(host):
    updater(host).install(OLD, "nima")
    assert status(host)["error"] == "not_newer"
    (host.home / ".git").mkdir()
    updater(host).install(NEW, "nima")
    assert status(host)["error"] == "managed_by_git"


def test_an_unhealthy_system_is_not_updated(host):
    host.stopped.add("rpbx_web")
    updater(host).install(NEW, "nima")
    assert status(host)["error"] == "not_healthy" and host.running["rpbx_api"] == OLD


@pytest.mark.parametrize("broken", [None, "trunks"])
def test_power_cut_at_every_moment(host, broken, tmp_path):
    """Again and again from the same start, each time cut one event later."""
    folder, backup = host.home.parent, tmp_path.parent / f"{tmp_path.name}-copy"
    shutil.copytree(folder, backup, symlinks=True)
    seen, cut = set(), 0
    while True:
        cut += 1
        host.cut_at = None
        shutil.rmtree(folder)
        shutil.copytree(backup, folder)
        host.__init__(folder)
        host.broken, host.cut_at = broken, cut
        try:
            updater(host).install(NEW, "nima")
        except PowerCut:
            pass
        else:
            break
        # And once more while it is being put right.
        host.cut_at = host.events + 1 + cut % 23
        try:
            updater(host).run()
        except PowerCut:
            pass
        host.cut_at = None
        updater(host).run()
        for name in (".job.json.part", ".trusted-keys.json.part"):
            (folder / "state" / name).unlink(missing_ok=True)
        seen.add(system(host))
    assert cut > 60
    assert seen == ({OLD, NEW} if broken is None else {OLD})


def test_only_root_may_change_the_files(tmp_path):
    assert update.only_root(Path("/usr/bin")) is True
    assert update.only_root(tmp_path) is False  # /tmp is open to everybody


def test_a_revocation_cannot_be_held_back(host, tmp_path):
    """The release does not have list 2, but the main branch does."""
    new = {"type": trust.KEYS_TYPE, "format": 1, "number": 2,
           "keys": {"spare": "RWQ" + "B" * 53, "new": "RWQ" + "C" * 53}}  # fmt: skip
    branch = {"keys-2.json": json.dumps(new).encode(), "keys-2.json.minisig": b"good"}
    release = host.files
    host.fetch = lambda url, limit: (branch if "/main/" in url else release).get(
        url.rpartition("/")[2]
    )
    updater(host).check()
    keys = tmp_path / "state/trusted-keys.json"
    assert json.loads(keys.read_text())["number"] == 2
    del branch["keys-2.json.minisig"]
    branch["keys-3.json"] = json.dumps(new | {"number": 3}).encode()
    refused(host, "not_trusted")
    assert json.loads(keys.read_text())["number"] == 2


def test_check_for_a_release(host):
    host.files["latest"] = json.dumps({"tag_name": "v0.9.0", "body": "News"}).encode()
    updater(host).check()
    assert status(host)["latest"] == {"version": NEW, "notes": "News"}
    host.files["latest"] = b"[]"
    updater(host).check()
    assert status(host)["check_error"] == "download_failed"
    assert status(host)["latest"]["version"] == NEW  # what was known stays
    host.files.pop("latest")
    updater(host).check()
    assert status(host)["latest"] is None


def test_daily_check_only_after_a_yes(host):
    host.files["latest"] = json.dumps({"tag_name": "v0.9.0", "body": "News"}).encode()
    fetched, fetch = [], host.fetch
    host.fetch = lambda url, limit: fetched.append(url) or fetch(url, limit)
    answer = host.home.parent / "data/hostd/update-auto-check.json"
    for text in (None, "false", "null", '"true"', "1", "{"):
        if text is not None:
            answer.write_text(text)
        updater(host).auto_check()
        assert not fetched, text
    answer.write_text("true")
    updater(host).auto_check()
    assert fetched and status(host)["latest"]["version"] == NEW


def test_request_of_the_panel(host):
    request = host.home.parent / "data/hostd/update-request.json"
    request.write_text(json.dumps({"action": "install", "version": NEW, "user": "nima"}))
    updater(host).run()
    assert system(host) == NEW and not request.exists() and status(host)["user"] == "nima"
    request.write_text(json.dumps({"action": "install", "version": "1.0.0; id", "user": "x"}))
    with pytest.raises(update.Problem):
        updater(host).run()

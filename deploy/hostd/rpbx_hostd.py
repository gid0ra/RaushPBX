#!/usr/bin/env python3
"""rpbx-hostd: the few things the panel may do on the host.

rpbx_api runs in a container without access to the host or to Docker. It asks this service through
a Unix socket. The service knows a fixed list of commands (COMMANDS); every argument is checked
here again, and nothing from a request ever reaches a shell.

One request per connection, one JSON object per line:

    {"command": "host.info", "args": {}, "user": "admin"}
    {"ok": true, "result": {...}}
    {"ok": false, "error": {"code": "unknown_command", "message": "..."}}

"hello" lists the commands. All others are written to the journal with the panel user; the panel's
audit log is written by rpbx_api. Needs only Python 3 (Debian 13). Installed by install.sh.
"""

import json
import os
import platform
import re
import shutil
import socket
import socketserver
import struct
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROTOCOL = 1
API_ID = 2001  # user and group of rpbx_api in its container
MAX_REQUEST = 64 * 1024
MAX_CLIENTS = 8
TIMEOUT = 10.0

_USER = re.compile(r"[^\x00-\x1f\x7f]{1,64}")


class Refused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Command:
    run: Callable[..., dict[str, Any]]
    # Name of each argument and its check. All are required; others are refused.
    args: dict[str, Callable[[Any], bool]] = field(default_factory=dict)


# ---------------------------------------------------------------------- commands
def _os_name() -> str:
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except OSError:
        return "Linux"


def host_info() -> dict[str, Any]:
    disk = shutil.disk_usage(SOCKET_DIR)
    return {
        "hostname": socket.gethostname(),
        "os": _os_name(),
        "kernel": platform.release(),
        "uptime_seconds": int(float(Path("/proc/uptime").read_text().split()[0])),
        "disk_total_bytes": disk.total,
        "disk_free_bytes": disk.free,
        "reboot_required": Path("/run/reboot-required").exists(),
    }


# Updates are the work of another service (deploy/update). This one only passes the wish on in a
# file, and shows what that service writes. rpbx_api cannot write to the directory.
FIREWALL_RULES = Path("/etc/rpbx/rpbx.nft")
UPDATE_CONFIG = Path("/etc/rpbx/update.json")
UPDATE_KEYS = Path("/var/lib/rpbx-update/trusted-keys.json")
_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")


def _update_missing() -> str | None:
    """Why this installation cannot update itself."""
    try:
        config = json.loads(UPDATE_CONFIG.read_text(encoding="utf-8"))
        if Path(config["home"], ".git").exists():
            return "managed_by_git"
        if not UPDATE_KEYS.exists():
            return "no_keys"
    except (OSError, ValueError, KeyError, TypeError):
        return "not_installed"
    return None


def update_status() -> dict[str, Any]:
    try:
        status = json.loads((SOCKET_DIR / "update-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        status = {}
    waiting = (SOCKET_DIR / "update-request.json").exists()
    return {
        "unavailable": _update_missing(),
        "requested": waiting,
        "status": status,
        "auto_check": _auto_check(),
    }


def _auto_check() -> bool | None:
    """May the daily timer ask GitHub for a new release? None: nobody was asked yet, so no."""
    try:
        value = json.loads((SOCKET_DIR / "update-auto-check.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, bool) else None


def update_auto(enabled: bool) -> dict[str, Any]:
    if reason := _update_missing():
        raise Refused("update_unavailable", reason)
    part = SOCKET_DIR / f".update-auto-check.{threading.get_ident()}"
    part.write_text(json.dumps(enabled), encoding="utf-8")
    os.replace(part, SOCKET_DIR / "update-auto-check.json")
    return {}


def _request_update(wish: dict[str, Any]) -> dict[str, Any]:
    if reason := _update_missing():
        raise Refused("update_unavailable", reason)
    part = SOCKET_DIR / f".update-request.{threading.get_ident()}"
    part.write_text(json.dumps(wish), encoding="utf-8")
    try:
        os.link(part, SOCKET_DIR / "update-request.json")
    except FileExistsError:
        raise Refused("busy", "another request is waiting") from None
    finally:
        part.unlink()
    return {}


def update_check() -> dict[str, Any]:
    return _request_update({"action": "check"})


def update_install(version: str, user: str) -> dict[str, Any]:
    return _request_update({"action": "install", "version": version, "user": user})


def firewall_refresh() -> dict[str, Any]:
    """The lists of the firewall (deploy/firewall) changed: its own service reads them again."""
    installed = FIREWALL_RULES.exists()
    if installed:
        (SOCKET_DIR / "firewall-request").touch()
    return {"installed": installed}


COMMANDS: dict[str, Command] = {
    "firewall.refresh": Command(firewall_refresh),
    "host.info": Command(host_info),
    "update.status": Command(update_status),
    "update.check": Command(update_check),
    "update.auto": Command(update_auto, {"enabled": lambda v: isinstance(v, bool)}),
    "update.install": Command(
        update_install,
        {
            "version": lambda v: isinstance(v, str) and bool(_VERSION.fullmatch(v)),
            "user": lambda v: isinstance(v, str) and bool(_USER.fullmatch(v)),
        },
    ),
}
SOCKET_DIR = Path("/")


# ---------------------------------------------------------------------- requests
def parse(line: bytes) -> tuple[str, dict[str, Any], str]:
    if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
        raise Refused("bad_request", "the request is too long or not complete")
    try:
        request = json.loads(line)
    except (ValueError, RecursionError) as exc:
        raise Refused("bad_request", "the request is not JSON") from exc
    if not isinstance(request, dict) or set(request) != {"command", "args", "user"}:
        raise Refused("bad_request", "command, args and user are needed, nothing else")
    command, args, user = request["command"], request["args"], request["user"]
    if not isinstance(command, str) or not isinstance(args, dict):
        raise Refused("bad_request", "wrong types")
    if not isinstance(user, str) or not _USER.fullmatch(user):
        raise Refused("bad_request", "bad user")
    return command, args, user


def execute(command: str, args: dict[str, Any]) -> dict[str, Any]:
    if command == "hello":
        if args:
            raise Refused("bad_arguments", "hello takes no arguments")
        return {"protocol": PROTOCOL, "commands": sorted(COMMANDS)}
    known = COMMANDS.get(command)
    if known is None:
        raise Refused("unknown_command", "unknown command")
    if set(args) != set(known.args):
        raise Refused("bad_arguments", "unexpected or missing arguments")
    for name, check in known.args.items():
        if not check(args[name]):
            raise Refused("bad_arguments", f"bad value for {name}")
    return known.run(**args)


def log(**entry: Any) -> None:
    """One JSON line for the journal; JSON escapes whatever a request contains."""
    print(json.dumps(entry), flush=True)


def answer(line: bytes) -> dict[str, Any]:
    command = user = None
    try:
        command, args, user = parse(line)
        result = execute(command, args)
    except Refused as exc:
        log(event="refused", command=(command or "")[:64], user=user, code=exc.code)
        return {"ok": False, "error": {"code": exc.code, "message": str(exc)}}
    except Exception as exc:
        log(event="failed", command=command, user=user, error=repr(exc))
        return {"ok": False, "error": {"code": "failed", "message": "the command failed"}}
    if command != "hello":
        log(event="done", command=command, user=user)
    return {"ok": True, "result": result}


class Handler(socketserver.StreamRequestHandler):
    timeout = TIMEOUT

    def handle(self) -> None:
        creds = self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        uid = struct.unpack("3i", creds)[1]
        if uid not in self.server.allowed_uids:
            log(event="refused", code="wrong_user", uid=uid)
            return
        if not self.server.slots.acquire(blocking=False):
            log(event="refused", code="busy")
            return
        try:
            reply = answer(self.rfile.readline(MAX_REQUEST + 1))
            self.wfile.write(json.dumps(reply).encode() + b"\n")
        except OSError:
            pass  # the other side went away or sent nothing in time
        finally:
            self.server.slots.release()


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path: Path, allowed_uids: frozenset[int], group: int | None) -> None:
        self.allowed_uids = allowed_uids
        self.slots = threading.BoundedSemaphore(MAX_CLIENTS)
        path.unlink(missing_ok=True)
        old = os.umask(0o177)
        try:
            super().__init__(str(path), Handler)
        finally:
            os.umask(old)
        if group is not None:
            os.chown(path, 0, group)
            os.chmod(path, 0o660)


def main() -> int:
    global SOCKET_DIR
    if len(sys.argv) != 2:
        print("usage: rpbx-hostd DIRECTORY", file=sys.stderr)
        return 2
    SOCKET_DIR = Path(sys.argv[1])
    with Server(SOCKET_DIR / "hostd.sock", frozenset({0, API_ID}), API_ID) as server:
        log(event="started", commands=sorted(COMMANDS))
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())

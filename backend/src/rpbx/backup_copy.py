"""Copies of backups on another machine: an SFTP server or an SMB share.

Every transfer runs in a process of its own (``python -m rpbx.backup_copy``): a target that stops
answering in the middle can then always be ended, and the answers of a foreign server are not
parsed inside the API. The process gets the task, with the password, on its standard input.

A copy gets its name only after it was read back and has the right size and SHA-256.
"""

import asyncio
import errno
import hashlib
import json
import logging
import os
import re
import secrets
import sys
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO

log = logging.getLogger(__name__)

BLOCK = 1 << 20
CONNECT_TIMEOUT = 15
STALLED = 90  # seconds without progress
SLOWEST = 50_000  # bytes per second; below this a transfer is given up
_HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?|[0-9a-fA-F:]{2,39}")
_SHARE = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]{1,80}")
PORTS = {"sftp": 22, "smb": 445}


class CopyError(Exception):
    """``code`` is the end of an error code of the API (backup.<code>)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code} {detail}".strip())
        self.code = code


@dataclass
class Target:
    kind: str  # sftp or smb
    host: str
    username: str
    port: int | None = None
    share: str = ""  # smb only
    folder: str = ""
    host_key: str = ""  # sftp only, OpenSSH format; confirmed by the admin
    password: str = ""

    def problem(self) -> str | None:
        """The name of the first field that cannot be right."""
        parts = self.folder.replace("\\", "/").split("/")
        checks = {
            "kind": self.kind in PORTS,
            "host": bool(_HOST.fullmatch(self.host)),
            "port": self.port is None or 0 < self.port < 65536,
            "username": 0 < len(self.username) <= 256 and self.username.isprintable(),
            "share": self.kind != "smb" or bool(_SHARE.fullmatch(self.share)),
            "folder": ".." not in parts and len(self.folder) <= 1000 and self.folder.isprintable(),
        }
        return next((name for name, good in checks.items() if not good), None)


# ---------------------------------------------------------------------- in the process
def _alive() -> None:
    print(".", flush=True)


class _Sftp:
    def __init__(self, sftp: Any, folder: str) -> None:
        self._sftp, self._folder = sftp, folder.rstrip("/") if folder != "/" else ""
        self._root = folder == "/"

    def _path(self, name: str) -> str:
        return f"{self._folder}/{name}" if self._folder or self._root else name

    async def check_room(self, size: int) -> None:
        import asyncssh

        # OpenSSH only says "failure" for a full disk. Not every server knows this question.
        with suppress(asyncssh.SFTPError):
            found = await self._sftp.statvfs(self._folder or ("/" if self._root else "."))
            if found.bavail * found.frsize < size:
                raise CopyError("target_full")

    async def write(self, name: str, source: BinaryIO) -> None:
        async with self._sftp.open(self._path(name), "wb") as file:
            while block := source.read(BLOCK):
                await file.write(block)
                _alive()

    async def digest(self, name: str, limit: int) -> tuple[int, str]:
        size, digest = 0, hashlib.sha256()
        async with self._sftp.open(self._path(name), "rb") as file:
            while block := await file.read(BLOCK):
                size += len(block)
                if size > limit:  # a server could go on for ever
                    break
                digest.update(block)
                _alive()
        return size, digest.hexdigest()

    async def rename(self, old: str, new: str) -> None:
        await self._sftp.rename(self._path(old), self._path(new))

    async def remove(self, name: str) -> None:
        import asyncssh

        with suppress(asyncssh.SFTPNoSuchFile):
            await self._sftp.remove(self._path(name))


class _Smb:
    """smbclient is not asynchronous; in this process nothing else has to run meanwhile."""

    def __init__(self, target: Target) -> None:
        folder = target.folder.replace("/", "\\").strip("\\")
        self._base = f"\\\\{target.host}\\{target.share}" + (f"\\{folder}" if folder else "")
        self._options = {"port": target.port or PORTS["smb"], "connection_cache": {}}

    def connect(self, target: Target) -> None:
        import smbclient

        smbclient.register_session(
            target.host,
            username=target.username,
            password=target.password,
            connection_timeout=CONNECT_TIMEOUT,
            **self._options,
        )

    def _path(self, name: str) -> str:
        return f"{self._base}\\{name}"

    async def check_room(self, size: int) -> None:
        import smbclient

        if smbclient.stat_volume(self._base, **self._options).caller_available_size < size:
            raise CopyError("target_full")

    async def write(self, name: str, source: BinaryIO) -> None:
        import smbclient

        with smbclient.open_file(self._path(name), mode="wb", **self._options) as file:
            while block := source.read(BLOCK):
                file.write(block)
                _alive()

    async def digest(self, name: str, limit: int) -> tuple[int, str]:
        import smbclient

        size, digest = 0, hashlib.sha256()
        with smbclient.open_file(self._path(name), mode="rb", **self._options) as file:
            while block := file.read(BLOCK):
                size += len(block)
                if size > limit:  # a server could go on for ever
                    break
                digest.update(block)
                _alive()
        return size, digest.hexdigest()

    async def rename(self, old: str, new: str) -> None:
        import smbclient

        smbclient.replace(self._path(old), self._path(new), **self._options)

    async def remove(self, name: str) -> None:
        import smbclient

        with suppress(FileNotFoundError):
            smbclient.remove(self._path(name), **self._options)


@asynccontextmanager
async def _connected(target: Target) -> AsyncIterator[_Sftp | _Smb]:
    if target.kind == "smb":
        remote = _Smb(target)
        remote.connect(target)
        yield remote
        return
    import asyncssh

    key = asyncssh.import_public_key(target.host_key)
    async with (
        asyncssh.connect(
            target.host,
            target.port or PORTS["sftp"],
            username=target.username,
            password=target.password,
            known_hosts=([key], [], []),
            client_keys=None,
            agent_path=None,
            config=None,
            connect_timeout=CONNECT_TIMEOUT,
            login_timeout=CONNECT_TIMEOUT,
        ) as connection,
        connection.start_sftp_client() as sftp,
    ):
        yield _Sftp(sftp, target.folder)


async def _transfer(remote: _Sftp | _Smb, source: BinaryIO, name: str) -> None:
    digest = hashlib.file_digest(source, "sha256").hexdigest()
    size = source.seek(0, os.SEEK_END)
    source.seek(0)
    await remote.check_room(size)
    part = f"{name}.{secrets.token_hex(4)}.part"
    try:
        try:
            await remote.write(part, source)
        except CopyError:
            raise
        except Exception:
            await remote.check_room(size)  # says "full" when that was the reason
            raise
        if await remote.digest(part, size) != (size, digest):
            raise CopyError("copy_damaged")
        await remote.rename(part, name)
    except BaseException:
        with suppress(Exception):
            await remote.remove(part)
        raise


async def _host_key(target: Target) -> dict[str, str]:
    import asyncssh

    found = await asyncio.wait_for(
        asyncssh.get_server_host_key(target.host, target.port or PORTS["sftp"], config=None),
        CONNECT_TIMEOUT,
    )
    if found is None:
        raise CopyError("target_unreachable")
    key = found.export_public_key("openssh").decode().strip()
    return {"host_key": " ".join(key.split()[:2]), "fingerprint": found.get_fingerprint()}


async def _work(task: dict[str, Any]) -> dict[str, Any]:
    target = Target(**task["target"])
    if task["action"] == "host_key":
        return await _host_key(target)
    async with _connected(target) as remote:
        if task["action"] == "test":
            name = f"raushpbx-test-{secrets.token_hex(4)}"
            with tempfile.TemporaryFile() as source:
                source.write(secrets.token_bytes(1000))
                source.seek(0)
                await _transfer(remote, source, name)
            await remote.remove(name)
            return {}
        with open(task["file"], "rb") as source:
            await _transfer(remote, source, Path(task["file"]).name)
        for name in task["remove"]:  # only now that the new one is good
            with suppress(Exception):
                await remote.remove(name)
    return {}


def _code(exc: BaseException) -> str:
    """What to tell the admin."""
    import asyncssh
    from smbprotocol import exceptions as smb

    if isinstance(exc, CopyError):
        return exc.code
    if isinstance(exc, asyncssh.HostKeyNotVerifiable):
        return "host_key_changed"
    number = getattr(exc, "errno", None)
    kinds = (
        ("target_login", (asyncssh.PermissionDenied, smb.LogonFailure)),
        ("target_full", (asyncssh.SFTPNoSpaceOnFilesystem, smb.DiskFull)),
        (
            "target_not_found",
            (asyncssh.SFTPNoSuchFile, asyncssh.SFTPNoSuchPath, smb.BadNetworkName),
        ),
        ("target_denied", (asyncssh.SFTPPermissionDenied, smb.AccessDenied)),
    )
    for code, types in kinds:
        if isinstance(exc, types):
            return code
    if number in (errno.ENOSPC, errno.EDQUOT):
        return "target_full"
    if number == errno.ENOENT:
        return "target_not_found"
    if number in (errno.EACCES, errno.EPERM):
        return "target_denied"
    if isinstance(exc, smb.SMBOSError | asyncssh.SFTPError):
        return "copy_failed"
    # smbprotocol raises ValueError when it cannot connect.
    if isinstance(exc, OSError | TimeoutError | ValueError | asyncssh.Error):
        return "target_unreachable"
    if isinstance(exc, smb.SMBConnectionClosed):
        return "target_unreachable"
    return "copy_failed"


def main() -> None:
    task = json.load(sys.stdin)
    try:
        answer = asyncio.run(_work(task))
    except Exception as exc:  # the caller needs an answer, whatever it was
        answer = {"error": _code(exc), "detail": type(exc).__name__}
    print(json.dumps(answer), flush=True)
    os._exit(0)  # do not wait for a connection to say goodbye


# ---------------------------------------------------------------------- in the API
async def _run(target: Target, action: str, size: int = 0, **more: Any) -> dict[str, Any]:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "rpbx.backup_copy",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={k: v for k, v in os.environ.items() if not k.startswith("RPBX_")},
    )
    last = b""
    # Written and read back; the rest is for connecting.
    limit = 300 + 2 * size / SLOWEST
    try:
        task = {"action": action, "target": asdict(target), **more}
        process.stdin.write(json.dumps(task).encode())
        process.stdin.close()
        async with asyncio.timeout(limit):
            while line := await asyncio.wait_for(process.stdout.readline(), STALLED):
                last = line
    except TimeoutError:
        raise CopyError("target_unreachable", "too slow or no progress") from None
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
        await process.wait()
    try:
        answer = json.loads(last)
    except ValueError:
        raise CopyError("copy_failed", "no answer") from None
    if "error" in answer:
        raise CopyError(answer["error"], answer.get("detail", ""))
    return answer


async def host_key(target: Target) -> dict[str, str]:
    """The key an SFTP server shows now, for the admin to compare."""
    return await _run(target, "host_key")


async def test(target: Target) -> None:
    """Write, read back and remove a small file."""
    await _run(target, "test")


async def copy(target: Target, file: Path, remove: list[str]) -> None:
    """Copy a backup and check it, then remove older copies."""
    await _run(target, "copy", file.stat().st_size, file=str(file), remove=remove)


if __name__ == "__main__":
    main()

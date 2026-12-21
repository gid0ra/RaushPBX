"""Atomic writes of the generated files, with a backup for rollback."""

import os
import tempfile
from pathlib import Path

# Readable by the asterisk group (the directory is setgid 2000), never by others.
FILE_MODE = 0o640

Snapshot = dict[str, bytes | None]


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        if hasattr(os, "fchmod"):  # not on Windows (local tests only)
            os.fchmod(fd, FILE_MODE)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_all(directory: Path, contents: dict[str, str]) -> Snapshot | None:
    """Write the files that changed. Returns the previous contents (None = file did not exist)
    for rollback, or None when nothing changed. Each replaced file is also kept as ``<name>.bak``.
    """
    previous: Snapshot = {}
    for name, text in contents.items():
        path = directory / name
        old = path.read_bytes() if path.exists() else None
        if old != text.encode("utf-8"):
            previous[name] = old
    if not previous:
        return None
    for name, old in previous.items():
        if old is not None:
            _atomic_write(directory / f"{name}.bak", old)
        _atomic_write(directory / name, contents[name].encode("utf-8"))
    return previous


def restore(directory: Path, snapshot: Snapshot) -> None:
    """Put back the files as they were before ``write_all``."""
    for name, old in snapshot.items():
        if old is None:
            (directory / name).unlink(missing_ok=True)
        else:
            _atomic_write(directory / name, old)

"""Client of rpbx-hostd, the small service on the host (deploy/hostd).

The service is optional. It listens on a Unix socket and knows only fixed commands; this process
has no other way to the host.
"""

import asyncio
import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.audit import audit
from rpbx.config import Settings
from rpbx.errors import AppError
from rpbx.models import User

MAX_ANSWER = 1024 * 1024


async def _ask(
    settings: Settings, command: str, args: dict[str, Any], user: str, timeout: float
) -> dict[str, Any]:
    unavailable = AppError(503, "host.unavailable", "The host service is not available")
    if not settings.hostd_socket:
        raise unavailable
    request = json.dumps({"command": command, "args": args, "user": user}).encode() + b"\n"
    writer = None
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_unix_connection(
                settings.hostd_socket, limit=MAX_ANSWER
            )
            writer.write(request)
            await writer.drain()
            answer = json.loads(await reader.readline())
    except (OSError, ValueError) as exc:  # not installed, stopped, no answer in time, no JSON
        raise unavailable from exc
    finally:
        if writer is not None:
            writer.close()
    if not isinstance(answer, dict) or not isinstance(answer.get("ok"), bool):
        raise unavailable
    if not answer["ok"]:
        code = (answer.get("error") or {}).get("code")
        raise AppError(502, "host.command_failed", f"The host service refused or failed: {code}")
    return answer["result"]


async def commands(settings: Settings) -> list[str] | None:
    """What the host service can do; None when it is not there."""
    try:
        return (await _ask(settings, "hello", {}, "panel", timeout=2.0))["commands"]
    except AppError:
        return None


async def update_status(settings: Settings) -> dict[str, Any]:
    """Asked every few seconds during an update and changes nothing, so it is not audited."""
    try:
        return await _ask(settings, "update.status", {}, "panel", timeout=5.0)
    except AppError:
        return {"unavailable": "no_service"}


async def refresh_firewall(settings: Settings) -> bool:
    try:
        await _ask(settings, "firewall.refresh", {}, "panel", timeout=5.0)
    except AppError:
        return False
    return True


async def run(
    db: AsyncSession,
    settings: Settings,
    command: str,
    args: dict[str, Any],
    *,
    actor: User,
    ip: str | None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Run a command for a panel user. The audit entry is stored first, so that no command runs
    without one."""
    audit(db, "host.command", actor=actor, target=command, ip=ip, details={"args": args})
    await db.commit()
    try:
        return await _ask(settings, command, args, actor.username, timeout)
    except AppError as exc:
        audit(db, "host.command_failed", actor=actor, target=command, ip=ip,
              details={"error": exc.message})  # fmt: skip
        await db.commit()
        raise

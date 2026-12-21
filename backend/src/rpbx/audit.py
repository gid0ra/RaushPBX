"""Write audit log entries."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.models import AuditLog, User


def audit(
    db: AsyncSession,
    action: str,
    *,
    actor: User | str,
    target: str | None = None,
    ip: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an entry to the current transaction; the caller commits."""
    db.add(
        AuditLog(
            actor_user_id=actor.id if isinstance(actor, User) else None,
            actor=actor.username if isinstance(actor, User) else actor,
            action=action,
            target=target,
            ip=ip,
            details=details,
        )
    )

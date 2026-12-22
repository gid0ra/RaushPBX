"""Call settings stored in app_settings (read by the API and the config generator)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.models import AppSetting

MAX_OUTBOUND_KEY = "calls.max_outbound"
INBOUND_DEFAULT_KEY = "calls.inbound_default"
# Calls to a number without an inbound route go here until an admin changes it.
INBOUND_DEFAULT = "1001"


async def max_outbound_calls(db: AsyncSession) -> int | None:
    """Total outside calls allowed at the same time; None = no limit."""
    row = await db.scalar(select(AppSetting).where(AppSetting.key == MAX_OUTBOUND_KEY))
    value = row.value if row else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


async def inbound_default_extension(db: AsyncSession) -> str | None:
    """Extension for calls to numbers without an inbound route; None = refuse them."""
    row = await db.scalar(select(AppSetting).where(AppSetting.key == INBOUND_DEFAULT_KEY))
    if row is None:
        return INBOUND_DEFAULT
    return row.value if isinstance(row.value, str) and row.value.isdigit() else None

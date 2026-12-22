"""Call settings stored in app_settings (read by the API and the config generator)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.models import AppSetting

MAX_OUTBOUND_KEY = "calls.max_outbound"


async def max_outbound_calls(db: AsyncSession) -> int | None:
    """Total outside calls allowed at the same time; None = no limit."""
    row = await db.scalar(select(AppSetting).where(AppSetting.key == MAX_OUTBOUND_KEY))
    value = row.value if row else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None

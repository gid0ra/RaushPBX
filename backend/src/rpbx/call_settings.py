"""Call settings stored in app_settings (read by the API and the config generator)."""

from zoneinfo import available_timezones

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.menus import DEST_TYPES
from rpbx.models import AppSetting
from rpbx.schedules import DEFAULT_TIMEZONE

MAX_OUTBOUND_KEY = "calls.max_outbound"
INBOUND_DEFAULT_KEY = "calls.inbound_default"
TIMEZONE_KEY = "calls.timezone"
CALL_WAITING_KEY = "calls.call_waiting"
# Calls to a number without an inbound route go here until an admin changes it.
INBOUND_DEFAULT = "1001"


async def max_outbound_calls(db: AsyncSession) -> int | None:
    """Total outside calls allowed at the same time; None = no limit."""
    row = await db.scalar(select(AppSetting).where(AppSetting.key == MAX_OUTBOUND_KEY))
    value = row.value if row else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


CALL_MESSAGES_KEY = "calls.messages"


async def call_messages(db: AsyncSession) -> bool:
    """Whether callers hear why a call did not work. Set by the setup of a new installation; an
    older one stays as it was until an admin switches it on."""
    row = await db.get(AppSetting, CALL_MESSAGES_KEY)
    return row is not None and row.value is True


async def call_waiting_default(db: AsyncSession) -> bool:
    """Whether an extension that is in a call gets a second one; an extension can differ."""
    row = await db.get(AppSetting, CALL_WAITING_KEY)
    return row is None or row.value is not False


SURVEY_KEY = "survey.enabled"


async def survey_enabled(db: AsyncSession) -> bool:
    """The main switch of the survey after queue calls; each queue has a switch of its own."""
    row = await db.get(AppSetting, SURVEY_KEY)
    return row is not None and row.value is True


# {"all": bool, ...}, see rpbx.call_recordings. Missing: off, and only an admin switches it on.
RECORDING_KEY = "recording.calls"


async def record_all_calls(db: AsyncSession) -> bool:
    """The main switch: every call is recorded, except where a rule says otherwise."""
    row = await db.get(AppSetting, RECORDING_KEY)
    return row is not None and isinstance(row.value, dict) and row.value.get("all") is True


HANGUP = {"type": "hangup"}


async def pbx_timezone(db: AsyncSession) -> str:
    """Time zone of office hours (an IANA name such as Asia/Tehran)."""
    row = await db.scalar(select(AppSetting).where(AppSetting.key == TIMEZONE_KEY))
    value = row.value if row else None
    return value if isinstance(value, str) and value in available_timezones() else DEFAULT_TIMEZONE


async def inbound_default(db: AsyncSession) -> dict[str, str]:
    """Destination of calls to numbers without an inbound route ({"type": "hangup"} = refuse).

    Stored as a destination; up to v0.3 as an extension number, or null for refuse.
    """
    row = await db.scalar(select(AppSetting).where(AppSetting.key == INBOUND_DEFAULT_KEY))
    if row is None:
        return {"type": "extension", "target": INBOUND_DEFAULT}
    value = row.value
    if isinstance(value, str) and value.isdigit():
        return {"type": "extension", "target": value}
    if (
        isinstance(value, dict)
        and value.get("type") in DEST_TYPES
        and value["type"] != "repeat"
        and (value["type"] == "hangup" or str(value.get("target", "")).isdigit())
    ):
        return {k: str(v) for k, v in value.items() if k in ("type", "target")}
    return dict(HANGUP)

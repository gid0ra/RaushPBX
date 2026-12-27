"""First start: the setup wizard in the panel and its one-time code.

A new device has no user. Whoever finishes the wizard becomes its admin, so it asks for a code
that only somebody at the device can see (``rpbx-admin setup-code``). Until that command has run
there is no code, and nothing can be set.

The wizard is closed for good once a user exists, however that user was made. Users are never
deleted, only disabled or given another role, so it cannot open again.
"""

import re
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import networks
from rpbx.crypto import SecretBox
from rpbx.models import AppSetting, User

CODE_KEY = "setup.code"
LANGUAGE_KEY = "panel.language"
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}\Z")
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # nothing that looks like something else
_LENGTH = 8


async def needed(db: AsyncSession) -> bool:
    return await db.scalar(select(User.id).limit(1)) is None


async def _stored_code(db: AsyncSession, box: SecretBox) -> str | None:
    value = await db.scalar(select(AppSetting.value).where(AppSetting.key == CODE_KEY))
    try:
        return box.decrypt(value) if isinstance(value, str) else None
    except ValueError:  # RPBX_SECRET_KEY was changed: a new code is made
        return None


async def device_code(db: AsyncSession, box: SecretBox) -> str:
    """The code to show on the device, made when there is none. The caller commits."""
    await networks.lock(db)
    code = await _stored_code(db, box)
    if code is None:
        code = "".join(secrets.choice(_ALPHABET) for _ in range(_LENGTH))
        await networks.store(db, CODE_KEY, box.encrypt(code))
    return f"{code[:4]}-{code[4:]}"


async def code_is_right(db: AsyncSession, box: SecretBox, typed: str) -> bool:
    code = await _stored_code(db, box)
    given = re.sub(r"[\s-]", "", typed).upper()
    return code is not None and secrets.compare_digest(code.encode(), given.encode())

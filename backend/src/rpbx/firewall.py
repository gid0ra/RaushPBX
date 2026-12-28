"""Tells the host's firewall (deploy/firewall, optional) that its lists changed.

The host reads the lists itself (``rpbx-admin list-networks`` and ``firewall-sources``); this only
says "now" instead of within five minutes. A management list that is being tried must be open at
once, and closed again when it was not confirmed.
"""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import hostd, networks
from rpbx.config import Settings
from rpbx.models import Trunk

log = logging.getLogger(__name__)


async def _lists(db: AsyncSession, settings: Settings) -> tuple:
    trunks = await db.scalars(select(Trunk.host).where(Trunk.enabled.is_(True)))
    return (
        networks.as_strings(await networks.phone_networks(db, settings)),
        networks.as_strings(await networks.management_networks(db, settings)),
        # A confirmation changes only this one.
        networks.as_strings(await networks.confirmed_management_networks(db, settings)),
        sorted(trunks),
    )


async def refresh_loop(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, interval: float = 3.0
) -> None:
    told: tuple | None = None
    while True:
        try:
            async with sessionmaker() as db:
                now = await _lists(db, settings)
            if now != told and await hostd.refresh_firewall(settings):
                told = now
        except (SQLAlchemyError, OSError) as exc:
            log.warning("firewall lists not read (%s), trying again", exc)
        await asyncio.sleep(interval)

"""Survey after a call in a queue: the caller gives a score from 1 to 5.

It plays when the main switch and the switch of the queue are on and the voice has all sentences;
which calls get it is decided in the dialplan ([rpbx-survey-possible] and [rpbx-survey] in
asterisk/templates/extensions_rpbx.conf.j2). The dialplan writes two events into the queue log,
so they have the call and the queue, are kept as long as the call records and are in the backup:

- RPBXSURVEYON: ``agent`` picked up a call that could have a survey.
- RPBXSURVEY: the survey was played. ``agent`` is who picked up, ``data1`` the score or "none",
  ``data2`` its seconds. They are in no time of conversation or waiting.
"""

import asyncio
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import own_voices, prompt_files, voices
from rpbx.asterisk.render import SURVEY_SENTENCES
from rpbx.config import Settings
from rpbx.errors import AppError
from rpbx.models import CallRecord, QueueEvent
from rpbx.queue_calls import QUEUE_PREFIX

EVENT = "RPBXSURVEY"
SCORES = ("1", "2", "3", "4", "5")


@dataclass(frozen=True)
class Score:
    queue: str
    member: str  # the extension that picked up
    score: int


def score_expr():
    """The score of an event as text; anything that is not a score is not there."""
    value = func.coalesce(QueueEvent.data1, func.split_part(QueueEvent.data, "|", 1))
    return func.substring(value, "^[1-5]$")


async def missing(db: AsyncSession, settings: Settings) -> list[str]:
    """The sentences of a survey that callers would not hear in the chosen voice."""
    packages = await asyncio.to_thread(own_voices.installed, settings)
    voice = await voices.chosen(db, packages)
    own: dict[str, Path] = {}
    if settings.sounds_dir:
        own = prompt_files.own_files(Path(settings.sounds_dir), voice.id)
    if voice.language == "en":  # ``silent`` counts on the prompts of Asterisk, without these
        return [n for n in SURVEY_SENTENCES if n not in own and n not in voice.files]
    return voices.silent(voice, packages, own, SURVEY_SENTENCES)


async def check_voice(db: AsyncSession, settings: Settings) -> None:
    """Before a survey is switched on."""
    if await missing(db, settings):
        raise AppError(409, "survey.no_voice", "The chosen voice does not have the survey prompts")


async def of_calls(db: AsyncSession, keys: Collection[str]) -> dict[str, list[Score]]:
    """The scores of these calls (``call_records.Call.key``), one for each queue: the last."""
    if not keys:
        return {}
    records = (
        select(CallRecord.uniqueid, CallRecord.linkedid)
        .where(CallRecord.linkedid.in_(keys))
        .distinct()
        .subquery()
    )
    rows = await db.execute(
        select(records.c.linkedid, QueueEvent.queuename, QueueEvent.agent, score_expr())
        .join_from(QueueEvent, records, records.c.uniqueid == QueueEvent.callid)
        .where(
            QueueEvent.event == EVENT,
            QueueEvent.queuename.startswith(QUEUE_PREFIX),
            score_expr().is_not(None),
        )
        .order_by(QueueEvent.id)
    )
    found: dict[str, dict[str, Score]] = {}
    for key, queue, member, score in rows:
        number = queue.removeprefix(QUEUE_PREFIX)
        found.setdefault(key, {})[number] = Score(number, member or "", int(score))
    return {key: list(scores.values()) for key, scores in found.items()}

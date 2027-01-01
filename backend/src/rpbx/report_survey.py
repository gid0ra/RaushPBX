"""Customer satisfaction in the manager's report: the scores of the survey after a call in a queue.

``queue_calls.surveys`` says which calls count. An average is always worked out from all scores of
the period, never from other averages, and stands next to how many scores it is made of and to how
many calls could have had one. Every count has a filter of the call list.
"""

from collections.abc import Sequence
from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import queue_calls
from rpbx.call_records import period_where
from rpbx.errors import AppError
from rpbx.models import CallQueue, Extension, QueueEvent, SurveyFollowUp
from rpbx.queue_calls import LOW, SURVEY, SURVEY_KINDS, SURVEY_ON, score_expr
from rpbx.report_trends import _today, rates_period, spans
from rpbx.reports import Period, names_of

SCORES = (5, 4, 3, 2, 1)
LOW_ROWS = 200  # so many low scores are listed: the open ones first, then the newest


def _rows(period: Period, queue: str):
    where = period_where(period.start, period.end)
    found = queue_calls.surveys(where, period.start, period.end, queue or queue_calls.ANY)
    return found.cte("surveys").prefix_with("MATERIALIZED")


def _average(total: int | None, count: int) -> float | None:
    return total / count if count else None


async def summary(db: AsyncSession, period: Period, queue: str = "") -> dict:
    """The scores of one period. ``queue``: a queue number, or nothing for all queues."""
    surveys = _rows(period, queue)
    s = surveys.c
    groups = await db.execute(
        select(s.kind, s.member, s.score, func.count()).group_by(s.kind, s.member, s.score)
    )
    kinds = dict.fromkeys(SURVEY_KINDS, 0)
    scores = dict.fromkeys(SCORES, 0)
    people: dict[str, dict] = {}
    for kind, member, score, count in groups:
        kinds[kind] += count
        if kind != "asked":
            continue
        one = people.setdefault(member or "", {"asked": 0, "scored": 0, "sum": 0})
        one["asked"] += count
        if score:
            scores[score] += count
            one["scored"] += count
            one["sum"] += score * count
    done = SurveyFollowUp
    low = (
        select(
            s.event_id, s.score, s.member, s.queue, s.caller, s.start, done.done_at, done.done_by
        )
        .outerjoin_from(surveys, done, done.event_id == s.event_id)
        .where(s.score <= LOW)
        .order_by(done.done_at.is_not(None), s.start.desc(), s.event_id.desc())
        .limit(LOW_ROWS)
    )
    low_rows = [dict(row._mapping) for row in await db.execute(low)]
    low_done = await db.scalar(
        select(func.count())
        .select_from(surveys.join(done, done.event_id == s.event_id))
        .where(s.score <= LOW)
    )
    names = await names_of(db, Extension)
    queues = await names_of(db, CallQueue)
    scored = sum(scores.values())
    members = [
        {
            "number": number,
            "name": names.get(number, ""),
            "asked": m["asked"],
            "scored": m["scored"],
            "average": _average(m["sum"], m["scored"]),
        }
        for number, m in people.items()
    ]
    return {
        "queue": queue,
        "since": await db.scalar(
            select(func.min(QueueEvent.time)).where(QueueEvent.event == SURVEY_ON)
        ),
        "asked": kinds["asked"],
        "scored": scored,
        "average": _average(sum(n * count for n, count in scores.items()), scored),
        "scores": [{"score": n, "count": count} for n, count in scores.items()],
        "transferred": kinds["transferred"],
        "off": kinds["off"],
        # By name, so that the table is no ranking by accident.
        "members": sorted(
            members, key=lambda m: (not m["name"], m["name"].casefold(), m["number"])
        ),
        "low_total": sum(count for n, count in scores.items() if n <= LOW),
        "low_done": low_done,
        "low": [
            row
            | {
                "caller": row["caller"] or "",
                "member": row["member"] or "",
                "member_name": names.get(row["member"], ""),
                "queue_name": queues.get(row["queue"], ""),
            }
            for row in low_rows
        ],
    }


async def trend(
    db: AsyncSession, last: date, zone: str, scales: Sequence[str], persian: bool, queue: str = ""
) -> dict[str, list[dict]]:
    """Scores and their average per week or month up to ``last``, by scale."""
    s = _rows(rates_period(last, zone, scales, persian), queue).c
    day = func.to_char(func.timezone(zone, s.start), "YYYY-MM-DD")
    rows = await db.execute(
        select(day, func.count(), func.count(s.score), func.coalesce(func.sum(s.score), 0))
        .where(s.kind == "asked")
        .group_by(day)
    )
    days = [(date.fromisoformat(d), *numbers) for d, *numbers in rows]
    today = _today(zone)
    found: dict[str, list[dict]] = {}
    for scale in scales:
        found[scale] = []
        for first, end in spans(last, scale, persian):
            inside = [n for d, *n in days if first <= d <= end]
            asked, scored, total = (sum(n[i] for n in inside) for i in range(3))
            found[scale].append(
                {
                    "first": first,
                    "last": end,
                    "asked": asked,
                    "scored": scored,
                    "average": _average(total, scored),
                    "finished": end < today,
                }
            )
    return found


async def follow_up(db: AsyncSession, event_id: int, done: bool, name: str) -> tuple[dict, bool]:
    """Marks a low score as taken care of, or as open again; who was first stays. Also returns
    whether this changed something. The caller commits."""
    score = await db.scalar(
        select(score_expr()).where(QueueEvent.id == event_id, QueueEvent.event == SURVEY)
    )
    if score is None or int(score) > LOW:
        raise AppError(404, "report.no_low_score", "There is no low score with this number")
    f = SurveyFollowUp
    if done:
        added = insert(f).values(event_id=event_id, done_by=name)
        changed = await db.scalar(added.on_conflict_do_nothing().returning(f.event_id))
    else:
        changed = await db.scalar(delete(f).where(f.event_id == event_id).returning(f.event_id))
    row = (await db.execute(select(f.done_at, f.done_by).where(f.event_id == event_id))).first()
    now = {"done_at": row.done_at, "done_by": row.done_by} if row else {}
    return {"done_at": None, "done_by": None} | now, changed is not None

"""What happened to each call in the call queues, from the queue log (see models/queue_event.py).

A *visit* is one call in one queue: a caller who came to the same queue twice in one call counts
once, with the better outcome. The queue log is joined to the call records, so a report counts
exactly the calls the call list shows (a call still in progress has no record yet).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Integer, Select, and_, case, cast, func, select
from sqlalchemy.dialects.postgresql import distinct_on

from rpbx.call_expr import call_key_expr, talk_expr
from rpbx.models import CallRecord, QueueEvent

QUEUE_PREFIX = "rpbx-"
# From the best to the worst. left: sent on without an answer (waited too long, nobody there, key
# pressed); refused: could not even join; unfinished: no end in the log (Asterisk was restarted).
OUTCOMES = ("answered", "abandoned", "left", "unfinished", "refused")
ANY = "any"
_LEFT = ("EXITWITHTIMEOUT", "EXITEMPTY", "EXITWITHKEY")
_EVENTS = ("ENTERQUEUE", "CONNECT", "ABANDON", "RPBXREFUSED", *_LEFT)


@dataclass(frozen=True)
class QueueFilter:
    queue: str = ANY
    outcome: str | None = None
    wait_from: int | None = None  # seconds, included
    wait_to: int | None = None  # seconds, not included
    member: str | None = None
    picked_up: bool = True  # with member: took the call, or let it ring


def _number(value):
    """A number from the queue log's text columns; anything else counts as not there."""
    return case((value.regexp_match("^[0-9]{1,8}$"), cast(value, Integer)))


def _in_period(start: datetime | None, end: datetime | None) -> list:
    where = [QueueEvent.queuename.startswith(QUEUE_PREFIX)]
    if start:
        where.append(QueueEvent.time >= start)
    if end:
        where.append(QueueEvent.time < end + timedelta(days=1))  # a call that began before the end
    return where


def visits(
    legs_where: Sequence, start: datetime | None, end: datetime | None, queue: str = ANY
) -> Select:
    """One row per call and queue: call_key, callid, queue, outcome, rank, wait, member, ring
    (seconds the phone rang before the member picked up), start and talk (seconds, as in the call
    list)."""
    q = QueueEvent

    def value(n: int):
        return _number(func.coalesce(getattr(q, f"data{n}"), func.split_part(q.data, "|", n)))

    answered, gave_up, left = q.event == "CONNECT", q.event == "ABANDON", q.event.in_(_LEFT)
    where = [*_in_period(start, end), q.event.in_(_EVENTS)]
    if queue != ANY:
        where.append(q.queuename == QUEUE_PREFIX + queue)
    events = (
        select(
            q.callid,
            q.queuename,
            func.bool_or(q.event == "ENTERQUEUE").label("entered"),
            func.bool_or(answered).label("answered"),
            func.bool_or(gave_up).label("abandoned"),
            func.bool_or(left).label("left"),
            # CONNECT has the seconds waited first; the others after the two positions.
            func.max(value(1)).filter(answered).label("wait_answered"),
            func.max(value(3)).filter(gave_up | left).label("wait_other"),
            func.max(value(3)).filter(answered).label("ring"),
            func.max(q.agent).filter(answered).label("member"),
        )
        .where(*where)
        .group_by(q.callid, q.queuename)
        .subquery()
    )
    key = call_key_expr()
    legs = (
        select(
            key.label("call_key"),
            CallRecord.uniqueid,
            func.min(func.min(CallRecord.start)).over(partition_by=key).label("start"),
            func.max(func.max(talk_expr())).over(partition_by=key).label("talk"),
        )
        .where(*legs_where)
        .group_by(key, CallRecord.uniqueid)
        .subquery()
    )
    e = events.c
    rank = case((e.answered, 0), (e.abandoned, 1), (e.left, 2), (e.entered, 3), else_=4)
    return select(
        legs.c.call_key,
        e.callid,
        func.substr(e.queuename, len(QUEUE_PREFIX) + 1).label("queue"),
        rank.label("rank"),
        case(*((rank == i, name) for i, name in enumerate(OUTCOMES))).label("outcome"),
        case((e.answered, e.wait_answered), else_=e.wait_other).label("wait"),
        e.member,
        e.ring,
        legs.c.start,
        legs.c.talk,
    ).join_from(events, legs, legs.c.uniqueid == e.callid)


def one_per_call(visit) -> Select:
    """The best visit of each call: for numbers over all queues together."""
    v = visit.c
    return select(visit).ext(distinct_on(v.call_key)).order_by(v.call_key, v.rank, v.queue)


def not_picked_up(visit, start: datetime | None, end: datetime | None) -> Select:
    """call_key, queue and member: the phone rang until its time was over, and this member did not
    take the call later either. Phones that stopped because a colleague was faster do not count."""
    q, v = QueueEvent, visit.c
    return (
        select(v.call_key, v.queue, q.agent.label("member"))
        .distinct()
        .join_from(q, visit, and_(v.callid == q.callid, q.queuename == QUEUE_PREFIX + v.queue))
        .where(
            *_in_period(start, end),
            q.event == "RINGNOANSWER",
            v.member.is_distinct_from(q.agent),
        )
    )


def keys(
    f: QueueFilter, legs_where: Sequence, start: datetime | None, end: datetime | None
) -> Select:
    """The calls a number of the queue report counts."""
    visit = visits(legs_where, start, end, f.queue).subquery()
    if f.member and not f.picked_up:
        missed = not_picked_up(visit, start, end).subquery().c
        return select(missed.call_key).where(missed.member == f.member)
    if f.queue == ANY:
        visit = one_per_call(visit).subquery()
    v = visit.c
    query = select(v.call_key)
    if f.outcome:
        query = query.where(v.outcome == f.outcome)
    else:
        query = query.where(v.outcome != "refused")
    if f.wait_from is not None:
        query = query.where(v.wait >= f.wait_from)
    if f.wait_to is not None:
        query = query.where(v.wait < f.wait_to)
    if f.member:
        query = query.where(v.member == f.member)
    return query

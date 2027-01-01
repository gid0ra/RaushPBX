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
from sqlalchemy.orm import aliased

from rpbx.call_expr import call_key_expr, talk_expr
from rpbx.models import CallRecord, QueueEvent

QUEUE_PREFIX = "rpbx-"
# From the best to the worst. left: sent on without an answer (waited too long, nobody there, key
# pressed); refused: could not even join; unfinished: no end in the log (Asterisk was restarted).
OUTCOMES = ("answered", "abandoned", "left", "unfinished", "refused")
ANY = "any"
_LEFT = ("EXITWITHTIMEOUT", "EXITEMPTY", "EXITWITHKEY")
_EVENTS = ("ENTERQUEUE", "CONNECT", "ABANDON", "RPBXREFUSED", *_LEFT)
# The survey after a call (rpbx.survey). asked: it was played or could have been (the caller hung up
# first); transferred: the agent passed the call on, so nobody is judged; off: answered without a
# survey (switched off at that time, or a call from an extension).
SURVEY_ON, SURVEY = "RPBXSURVEYON", "RPBXSURVEY"
SURVEY_KINDS = ("asked", "transferred", "off")
SURVEY_FILTERS = (*SURVEY_KINDS, "scored", "low", "1", "2", "3", "4", "5")
LOW = 2  # this score and the ones below are followed up
_MOVED = ("BLINDTRANSFER", "ATTENDEDTRANSFER")


@dataclass(frozen=True)
class QueueFilter:
    queue: str = ANY
    outcome: str | None = None
    wait_from: int | None = None  # seconds, included
    wait_to: int | None = None  # seconds, not included
    member: str | None = None
    picked_up: bool = True  # with member: took the call, or let it ring
    survey: str | None = None  # one of SURVEY_FILTERS; member is then who was judged
    score_id: int | None = None  # the one call with this score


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


def score_expr(event=QueueEvent):
    """The score of an event of the survey as text; anything that is not a score is not there."""
    value = func.coalesce(event.data1, func.split_part(event.data, "|", 1))
    return case((event.event == SURVEY, func.substring(value, "^[1-5]$")))


def surveys(
    legs_where: Sequence, start: datetime | None, end: datetime | None, queue: str = ANY
) -> Select:
    """One row per call that was answered in a queue: call_key, queue, kind (SURVEY_KINDS), member
    (who is judged), score (a number or nothing), event_id (the score's), caller and start. A call
    that was answered in several queues counts once, for the last one with a survey."""
    q = QueueEvent

    def last(*names: str):
        return func.max(q.id).filter(q.event.in_(names))

    where = [*_in_period(start, end), q.event.in_(("CONNECT", SURVEY_ON, SURVEY, *_MOVED))]
    if queue != ANY:
        where.append(q.queuename == QUEUE_PREFIX + queue)
    events = (
        select(
            q.callid,
            q.queuename,
            last(SURVEY_ON).label("possible"),
            last(SURVEY).label("played"),
            last(*_MOVED).label("moved"),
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
            func.min(CallRecord.rpbx_from).label("caller"),
            func.min(func.min(CallRecord.start)).over(partition_by=key).label("start"),
        )
        .where(*legs_where)
        .group_by(key, CallRecord.uniqueid)
        .subquery()
    )
    e, judged = events.c, aliased(QueueEvent)
    rank = case(
        (e.played.is_not(None), 0),
        (e.possible > func.coalesce(e.moved, 0), 0),
        (e.possible.is_not(None), 1),
        else_=2,
    )
    rows = (
        select(
            legs.c.call_key,
            func.substr(e.queuename, len(QUEUE_PREFIX) + 1).label("queue"),
            rank.label("rank"),
            case(*((rank == i, name) for i, name in enumerate(SURVEY_KINDS))).label("kind"),
            judged.agent.label("member"),
            cast(score_expr(judged), Integer).label("score"),
            judged.id.label("event_id"),
            legs.c.caller,
            legs.c.start,
        )
        .join_from(events, legs, legs.c.uniqueid == e.callid)
        .outerjoin(judged, judged.id == func.coalesce(e.played, e.possible))
        .subquery()
    )
    r = rows.c
    return (
        select(rows)
        .ext(distinct_on(r.call_key))
        .order_by(r.call_key, r.rank, r.event_id.desc().nulls_last(), r.queue)
    )


def _survey_keys(
    f: QueueFilter, legs_where: Sequence, start: datetime | None, end: datetime | None
) -> Select:
    s = surveys(legs_where, start, end, f.queue).subquery().c
    query = select(s.call_key)
    if f.survey in SURVEY_KINDS:
        query = query.where(s.kind == f.survey)
    elif f.survey == "scored":
        query = query.where(s.score.is_not(None))
    elif f.survey == "low":
        query = query.where(s.score <= LOW)
    elif f.survey:
        query = query.where(s.score == int(f.survey))
    if f.score_id is not None:
        query = query.where(s.event_id == f.score_id, s.score.is_not(None))
    if f.member:
        query = query.where(s.member == f.member)
    return query


def keys(
    f: QueueFilter, legs_where: Sequence, start: datetime | None, end: datetime | None
) -> Select:
    """The calls a number of the queue report counts."""
    if f.survey or f.score_id is not None:
        return _survey_keys(f, legs_where, start, end)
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

"""SQL expressions over one call record (table cdr); what they mean is told in ``call_records``."""

from sqlalchemy import Integer, Text, and_, case, cast, func, or_

from rpbx.models import CallRecord

ANSWERED = CallRecord.disposition == "ANSWERED"
PICKED_UP = and_(
    ANSWERED, func.coalesce(CallRecord.dstchannel, "") != "", CallRecord.rpbx_result.is_(None)
)
# The time a caller spends in the survey after the agent has left: no other phone was tried.
SURVEY = func.coalesce(CallRecord.dcontext, "") == "rpbx-survey"
SERVICE = and_(
    CallRecord.rpbx_direction == "internal",
    or_(CallRecord.rpbx_to == "600", CallRecord.rpbx_to.startswith("*")),
)


def result_expr():
    return case(
        (PICKED_UP, "answered"),
        (CallRecord.rpbx_result.is_not(None), CallRecord.rpbx_result),
        (and_(ANSWERED, SERVICE), "service"),
        # Only a menu, group or queue took the call: no phone is in the record.
        (and_(ANSWERED, func.coalesce(CallRecord.rpbx_ivr, "") != ""), "no-answer"),
        (ANSWERED, "unknown"),
        (CallRecord.disposition == "NO ANSWER", "no-answer"),
        (CallRecord.disposition == "BUSY", "busy"),
        else_="failed",
    )


def rank_expr():
    """Which record of a call tells its result: the lowest."""
    return case(
        (PICKED_UP, 0),
        (CallRecord.rpbx_result.is_not(None), 1),
        (and_(ANSWERED, SERVICE), 2),
        (~ANSWERED, 3),
        else_=4,
    )


def answer_expr():
    """When a person (or voicemail) picked up; nothing for calls nobody took."""
    picked_up = func.to_timestamp(CallRecord.rpbx_picked_up)
    return case(
        # A record after a transfer still has the time of the first pick-up: the later one counts.
        (PICKED_UP, func.greatest(CallRecord.answer, picked_up)),
        (or_(result_expr().in_(("no-answer", "unknown")), ~ANSWERED), None),
        else_=CallRecord.answer,
    )


def talk_expr():
    since_pick_up = cast(func.extract("epoch", CallRecord.end - answer_expr()), Integer)
    return case(
        (answer_expr().is_(None), 0),
        (
            and_(PICKED_UP, CallRecord.rpbx_picked_up.is_not(None)),
            func.greatest(func.coalesce(since_pick_up, 0), 0),
        ),
        else_=func.coalesce(CallRecord.billsec, 0),
    )


def call_key_expr():
    """The records of one call have the same value here."""
    return func.coalesce(CallRecord.linkedid, CallRecord.uniqueid, cast(CallRecord.id, Text))


def rung_extension_expr():
    """The extension whose phone was called: from the channel PJSIP/<number>-... (nothing for a
    trunk). Without a regular expression: those took most of the time of a report."""
    name = func.split_part(func.split_part(CallRecord.dstchannel, "/", 2), "-", 1)
    is_number = and_(name != "", func.translate(name, "0123456789", "") == "")
    return case((and_(CallRecord.dstchannel.startswith("PJSIP/"), is_number), name))


def target_expr():
    """The extension this record is about: its phone rang, or it was called while the phone was
    away (then there is no channel, only the number)."""
    return func.coalesce(
        rung_extension_expr(),
        case(
            (func.coalesce(CallRecord.rpbx_ivr, "") != "", None),
            (CallRecord.rpbx_direction == "internal", CallRecord.rpbx_to),
            else_=CallRecord.rpbx_extension,
        ),
    )

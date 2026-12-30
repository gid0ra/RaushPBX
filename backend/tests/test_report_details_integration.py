"""The manager's report: one queue, one extension, where calls were lost, and that the call list
shows for each number exactly the calls it counts."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text

from rpbx.db import make_engine
from rpbx.main import create_app
from rpbx.models import AuditLog, CallQueue, CallRecord, QueueEvent

from .conftest import TEST_DATABASE_URL
from .test_reports_integration import leg, t
from .test_trunks_integration import _clean, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

PERIOD = "from=2026-12-22&to=2026-12-24"
DAYS = {"first_day": "2026-12-22", "last_day": "2026-12-24"}


def inbound(call: str, start: datetime, disposition: str, phone: str = "", talk: int = 0, **more):
    values = {"direction": "inbound", "from": f"0912{call}", "to": "021555", "trunk": "trunk-sim"}
    return leg(call, start, disposition, phone, talk, **values | more)


LEGS = [
    # 1 waits 5 s in queue 2200; 1003 lets it ring, 1004 takes it
    inbound("1", t(22, 6), "NO ANSWER", "1003", ivr="2000:1/2200"),
    inbound("1", t(22, 6), "ANSWERED", "1004", 60, ivr="2000:1/2200"),
    # 2 waits 20 s, 1003 takes it
    inbound("2", t(22, 6, 30), "ANSWERED", "1003", 30, ivr="2000:1/2200"),
    # 3 gives up after 45 s; 1003 and 1004 let it ring
    inbound("3", t(22, 7), "NO ANSWER", "1003", ivr="2200"),
    inbound("3", t(22, 7), "NO ANSWER", "1004", ivr="2200"),
    # 4 waits too long in 2200, goes on to 2201 and is taken there
    inbound("4", t(23, 7), "NO ANSWER", "1004", ivr="2200/2201"),
    inbound("4", t(23, 7, 2), "ANSWERED", "1005", 10, ivr="2200/2201"),
    # 5: the queue is full
    inbound("5", t(23, 8), "ANSWERED", ivr="2200"),
    # 6: Asterisk was restarted while it waited
    inbound("6", t(23, 9), "ANSWERED", ivr="2201"),
    # lost in a menu, at a phone, at a group, in a voicemail box, without a route
    inbound("7", t(24, 6), "ANSWERED", talk=9, ivr="2000"),
    inbound("8", t(24, 6), "NO ANSWER", "1004", extension="1004"),
    inbound("9", t(24, 6), "NO ANSWER", "1004", ivr="2100"),
    inbound("10", t(24, 7), "ANSWERED", talk=5, extension="1004", result="voicemail"),
    inbound("11", t(24, 7), "NO ANSWER", result="no-route"),
    # 1004 takes a direct call and one of a group, and calls
    inbound("12", t(24, 8), "ANSWERED", "1004", 100, extension="1004"),
    inbound("13", t(24, 8), "ANSWERED", "1004", 20, ivr="2100"),
    *(
        leg(f"o{i}", t(24, 9), how, "", talk, direction="outbound", extension="1004", to="0912", **more)
        | {"rpbx_from": "1004", "dstchannel": "PJSIP/trunk-sim-1"}
        for i, (how, talk, more) in enumerate(
            [
                ("ANSWERED", 40, {}),
                ("NO ANSWER", 0, {"result": "no-answer"}),
                ("BUSY", 0, {"result": "busy"}),
            ]
        )
    ),
    leg("i", t(24, 9), "ANSWERED", "1003", 7, direction="internal", **{"from": "1004"}, to="1003"),
    leg("s", t(24, 9), "ANSWERED", talk=7, direction="internal", **{"from": "1004"}, to="*97"),
]  # fmt: skip


def ev(call: str, when: datetime, name: str, *data: str, queue="2200", agent="NONE") -> dict:
    values = {f"data{i}": v for i, v in enumerate(data, 1)}
    row = {"callid": call, "time": when, "queuename": f"rpbx-{queue}", "event": name}
    return row | {"agent": agent, **values}


EVENTS = [
    ev("1", t(22, 6), "ENTERQUEUE"),
    ev("1", t(22, 6, 0, 4), "RINGNOANSWER", "4000", agent="1003"),
    ev("1", t(22, 6, 0, 5), "CONNECT", "5", "x", "4", agent="1004"),
    ev("2", t(22, 6, 30), "ENTERQUEUE"),
    ev("2", t(22, 6, 30, 9), "RINGNOANSWER", "9000", agent="1003"),  # takes it later
    ev("2", t(22, 6, 30, 20), "CONNECT", "20", "x", "4", agent="1003"),
    ev("3", t(22, 7), "ENTERQUEUE"),
    *(ev("3", t(22, 7, 0, s), "RINGNOANSWER", "9000", agent="1003") for s in (10, 30)),
    ev("3", t(22, 7, 0, 30), "RINGNOANSWER", "9000", agent="1004"),
    ev("3", t(22, 7, 0, 45), "ABANDON", "1", "1", "45"),
    ev("4", t(23, 7), "ENTERQUEUE"),
    ev("4", t(23, 7, 1), "EXITWITHTIMEOUT", "1", "1", "60"),
    ev("4", t(23, 7, 1), "ENTERQUEUE", queue="2201"),
    ev("4", t(23, 7, 1, 12), "CONNECT", "12", "x", "4", queue="2201", agent="1005"),
    ev("5", t(23, 8), "RPBXREFUSED", "FULL"),
    ev("6", t(23, 9), "ENTERQUEUE", queue="2201"),
    ev("unknown", t(23, 9), "ENTERQUEUE"),  # no call record yet: still in progress
]


async def _fill() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE cdr, queue_log"))
        for values in LEGS:
            await conn.execute(insert(CallRecord).values(**values))
        for values in EVENTS:
            await conn.execute(insert(QueueEvent).values(**values))
        await conn.execute(insert(CallQueue).values(number="2200", name="Sales", members=[]))
    await engine.dispose()


@pytest.fixture
def admin(settings):
    with TestClient(create_app(settings)) as client:
        asyncio.run(_fill())
        yield login(client, "admin")


def get(client, path: str) -> dict:
    resp = client.get(f"/api/reports/{path}?{PERIOD}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def listed(client, **params) -> int:
    resp = client.get("/api/cdr", params=DAYS | {"counted": True} | params)
    assert resp.status_code == 200, resp.text
    return resp.json()["total"]


def test_where_calls_were_lost(admin):
    body = get(admin, "calls")
    assert body["lost"] == {"queue": 3, "menu": 1, "ring": 2, "voicemail": 1, "refused": 1}
    assert sum(body["lost"].values()) == body["totals"]["inbound_missed"]
    for place, count in body["lost"].items():
        assert listed(admin, lost=place) == count, place
    assert listed(admin, lost="any") == body["totals"]["inbound_missed"]


def test_totals_days_and_hours_lead_to_their_calls(admin):
    body = get(admin, "calls")
    assert body["totals"]["service"] == 1 and body["totals"]["total"] == listed(admin)

    def check(counts: dict, **where):
        assert counts["total"] == listed(admin, **where)
        assert counts["inbound"] == listed(admin, direction="inbound", **where)
        assert counts["inbound_missed"] == listed(admin, lost="any", **where)
        for way in ("inbound", "outbound"):
            taken = listed(admin, direction=way, result="answered", **where)
            assert counts[f"{way}_answered"] == taken

    check(body["totals"])
    for day in body["days"]:
        check(day, first_day=day["date"], last_day=day["date"])
    for hour in body["hours"]:
        check(hour, weekday=hour["weekday"], hour=hour["hour"])


def check_queue(client, counts: dict, queue: str, **where) -> None:
    assert counts["entered"] == listed(client, queue=queue, **where)
    outcomes = ("answered", "abandoned", "left", "unfinished", "refused")
    for outcome in outcomes:
        found = listed(client, queue=queue, queue_result=outcome, **where)
        assert counts[outcome] == found, (queue, outcome)
    assert counts["entered"] == sum(counts[o] for o in outcomes[:-1])
    quick = {"queue": queue, "queue_result": "answered", "wait_to": 20}
    assert counts["in_target"] == listed(client, **quick, **where)


def test_queues_together_and_apart(admin):
    body = get(admin, "calls")
    keys = ("entered", "answered", "abandoned", "left", "unfinished", "refused", "in_target")
    rows = {q["number"]: tuple(q[k] for k in keys) for q in body["queues"]}
    assert rows == {"2200": (4, 2, 1, 1, 0, 1, 1), "2201": (2, 1, 0, 0, 1, 0, 1)}
    # Call 4 was in both queues; here it is one answered call.
    assert tuple(body["queue_totals"][k] for k in keys) == (5, 3, 1, 0, 1, 1, 2)
    assert body["queue_totals"]["wait_average"] == round((5 + 20 + 12) / 3)
    check_queue(admin, body["queue_totals"], "any")
    for queue in body["queues"]:
        check_queue(admin, queue, queue["number"])


def test_one_queue(admin):
    body = get(admin, "queues/2200")
    assert body["name"] == "Sales" and body["target"] == 20
    assert body["totals"] == {
        k: v for k, v in get(admin, "calls")["queues"][0].items() if k in body["totals"]
    }
    assert [(h["hour"], h["entered"]) for h in body["hours"]] == [(9, 1), (10, 3), (11, 0)]
    for hour in body["hours"]:
        numbers = {k: v for k, v in hour.items() if k != "hour"}
        check_queue(admin, numbers, "2200", hour=hour["hour"])
    waits = [tuple(w.values()) for w in body["waits"]]
    assert waits == [
        (0, 10, 1, 0, 0),
        (10, 20, 0, 0, 0),
        (20, 40, 1, 0, 0),
        (40, 60, 0, 1, 0),
        (60, None, 0, 0, 1),
    ]
    for wait in body["waits"]:
        for outcome in ("answered", "abandoned", "left"):
            limits = {"wait_from": wait["start"]}
            if wait["end"]:
                limits["wait_to"] = wait["end"]
            found = listed(admin, queue="2200", queue_result=outcome, **limits)
            assert found == wait[outcome]
    members = {m["number"]: (m["answered"], m["not_picked_up"], m["talk"]) for m in body["members"]}
    assert members == {"1003": (1, 2, 30), "1004": (1, 1, 60)}
    for number, (answered, rang, _talk) in members.items():
        who = {"queue": "2200", "member": number}
        assert listed(admin, **who) == answered
        assert listed(admin, **who, member_result="not-picked-up") == rang


def test_one_extension(admin):
    body = get(admin, "extensions/1004")
    assert (body["made"], body["made_answered"]) == (4, 2)  # without the call to *97
    assert body["received"] == 3 and body["talk"] == 60 + 100 + 20 + 40 + 7
    assert body["talk_average"] == round(body["talk"] / 5)
    sources = {s["number"]: s["count"] for s in body["sources"]}
    assert sources == {"2200": 1, "": 1, "2100": 1}
    for number, count in sources.items():
        via = number or "direct"
        assert listed(admin, extension="1004", role="received", via=via) == count
    # missed: calls 3, 8, 9, 10; a colleague took 4
    assert (body["missed"], body["not_taken"]) == (4, 5)
    for role in ("made", "received", "missed"):
        assert listed(admin, extension="1004", role=role) == body[role], role
    assert listed(admin, extension="1004", role="not-taken") == body["not_taken"]
    results = {(r["direction"], r["result"]): r["count"] for r in body["results"]}
    assert sum(results.values()) == body["made"] and results["outbound", "busy"] == 1
    for (way, result), count in results.items():
        where = {"extension": "1004", "role": "made", "direction": way, "result": result}
        assert listed(admin, **where) == count
    for key in ("made", "received", "talk"):
        assert sum(d[key] for d in body["days"]) == body[key]
    # The table of all extensions says the same.
    row = next(e for e in get(admin, "calls")["extensions"] if e["number"] == "1004")
    assert all(row[k] == body[k] for k in ("made", "made_answered", "received", "missed", "talk"))


def test_nobody_and_nothing(admin):
    for path in ("queues/2299", "extensions/1999"):
        body = get(admin, path)
        assert body["name"] == ""
    assert get(admin, "queues/2299")["totals"]["entered"] == 0
    assert get(admin, "extensions/1999")["talk_average"] is None


@pytest.mark.parametrize(
    "query",
    ["role=made", "member=1001", "wait_to=5", "queue_result=answered", "queue=x", "hour=24"],
)
def test_filters_that_make_no_sense(admin, query):
    assert admin.get(f"/api/cdr?{query}").status_code == 422


def test_the_target_can_be_set(admin, settings):
    assert admin.get("/api/settings/reports").json() == {"answer_target": 20}
    assert admin.put("/api/settings/reports", json={"answer_target": 4}).status_code == 422
    assert admin.put("/api/settings/reports", json={"answer_target": 21}).status_code == 200
    body = get(admin, "queues/2200")
    assert body["target"] == 21 and body["totals"]["in_target"] == 2
    with TestClient(create_app(settings)) as other:
        oper = login(other, "oper")
        assert oper.get("/api/settings/reports").json() == {"answer_target": 21}
        assert oper.put("/api/settings/reports", json={"answer_target": 30}).status_code == 403

    async def details():
        engine = make_engine(TEST_DATABASE_URL)
        async with engine.begin() as conn:
            found = await conn.scalar(select(AuditLog.details).where(AuditLog.target == "reports"))
        await engine.dispose()
        return found

    assert asyncio.run(details()) == {"answer_target": {"from": 20, "to": 21}}


def test_days_before_the_first_record(admin):
    body = get(admin, "calls")
    assert body["calls_since"].startswith("2026-12-22T06:00:00")
    assert datetime.fromisoformat(body["queues_since"]) - t(22, 6).astimezone(UTC) == timedelta(0)

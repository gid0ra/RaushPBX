"""Call records API against real PostgreSQL + Redis: one row per call, filters, paging,
summary, CSV export, permissions and retention."""

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text

from rpbx import call_records as cr
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog, CallRecord, QueueEvent

from .conftest import TEST_DATABASE_URL
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration


def t(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)


RECORDS = [
    # A: outbound, first trunk failed, second answered (one call, two records + a helper leg)
    dict(
        linkedid="A",
        start=t(22, 10),
        end=t(22, 10, 0, 1),
        disposition="FAILED",
        billsec=0,
        rpbx_direction="outbound",
        rpbx_from="1001",
        rpbx_to="+989121234567",
        rpbx_extension="1001",
        rpbx_trunk="trunk-bad",
    ),
    dict(
        linkedid="A",
        start=t(22, 10, 0, 1),
        answer=t(22, 10, 0, 5),
        end=t(22, 10, 1, 5),
        disposition="ANSWERED",
        billsec=60,
        rpbx_direction="outbound",
        rpbx_from="1001",
        rpbx_to="+989121234567",
        rpbx_extension="1001",
        rpbx_trunk="trunk-sim",
        dstchannel="PJSIP/trunk-sim-00000002",
    ),
    dict(linkedid="A", start=t(22, 10), end=t(22, 10, 1, 5), disposition="ANSWERED", billsec=60),
    # B: inbound through voice menus 2000 (key 1) and 2001 (no key), not answered. The
    # longest menu path of the call is shown.
    dict(
        linkedid="B",
        start=t(22, 11),
        end=t(22, 11, 0, 5),
        disposition="NO ANSWER",
        billsec=0,
        rpbx_direction="inbound",
        rpbx_from="09123334444",
        rpbx_to="02155550000",
        rpbx_trunk="trunk-sim",
        rpbx_ivr="2000",
    ),
    dict(
        linkedid="B",
        start=t(22, 11),
        end=t(22, 11, 0, 20),
        disposition="NO ANSWER",
        billsec=0,
        rpbx_direction="inbound",
        rpbx_from="09123334444",
        rpbx_to="02155550000",
        rpbx_extension="1002",
        rpbx_trunk="trunk-sim",
        rpbx_ivr="2000:1/2001:-",
    ),
    # C: outbound refused (permission)
    dict(
        linkedid="C",
        start=t(22, 12),
        end=t(22, 12, 0, 2),
        disposition="NO ANSWER",
        billsec=0,
        rpbx_direction="outbound",
        rpbx_from="1002",
        rpbx_to="0044123",
        rpbx_extension="1002",
        rpbx_result="denied",
    ),
    # D: internal, the day before
    dict(
        linkedid="D",
        start=t(21, 9),
        answer=t(21, 9, 0, 3),
        end=t(21, 9, 0, 33),
        disposition="ANSWERED",
        billsec=30,
        rpbx_direction="internal",
        rpbx_from="1001",
        rpbx_to="1002",
        rpbx_extension="1001",
        dstchannel="PJSIP/1002-00000004",
    ),
    # E: more than a year old
    dict(
        linkedid="E",
        start=datetime(2025, 11, 1, 8, tzinfo=UTC),
        end=datetime(2025, 11, 1, 8, 1, tzinfo=UTC),
        disposition="BUSY",
        billsec=0,
        rpbx_direction="internal",
        rpbx_from="1001",
        rpbx_to="1003",
        rpbx_extension="1001",
    ),
]


async def _insert() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE cdr"))
        for r in RECORDS:
            await conn.execute(insert(CallRecord).values(**r))
    await engine.dispose()


@pytest.fixture
def client(settings):
    asyncio.run(_insert())
    with TestClient(create_app(settings)) as c:
        yield c


def ids(resp) -> list[str]:
    assert resp.status_code == 200, resp.text
    return [(i["from_number"], i["to_number"]) for i in resp.json()["items"]]


def test_one_row_per_call_newest_first(client):
    admin = login(client, "admin")
    body = admin.get("/api/cdr").json()
    assert body["total"] == 5
    assert [i["to_number"] for i in body["items"]] == [
        "0044123",
        "02155550000",
        "+989121234567",
        "1002",
        "1003",
    ]
    a = body["items"][2]
    assert a["result"] == "answered" and a["trunk"] == "sim" and a["records"] == 2
    assert a["start"].startswith("2026-12-22T10:00:00") and a["duration"] == 65
    assert a["talk"] == 60 and a["direction"] == "outbound" and a["extension"] == "1001"
    assert a["menus"] == []
    b = body["items"][1]
    assert b["records"] == 2 and b["extension"] == "1002"
    assert b["menus"] == [{"number": "2000", "keys": ["1"]}, {"number": "2001", "keys": ["-"]}]
    results = {i["to_number"]: i["result"] for i in body["items"]}
    assert results == {
        "0044123": "denied",
        "02155550000": "no-answer",
        "+989121234567": "answered",
        "1002": "answered",
        "1003": "busy",
    }


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("direction=inbound", [("09123334444", "02155550000")]),
        ("result=denied", [("1002", "0044123")]),
        ("extension=1002", [("1002", "0044123"), ("09123334444", "02155550000"), ("1001", "1002")]),
        ("number=0912", [("09123334444", "02155550000")]),
        ("number=912", [("09123334444", "02155550000"), ("1001", "+989121234567")]),
        ("number=%2B98912", [("1001", "+989121234567")]),
        ("menu=2000", [("09123334444", "02155550000")]),
        ("menu=2001", [("09123334444", "02155550000")]),
        ("menu=200", []),
        ("menu=1", []),
        (
            "from=2026-12-22T00:00:00Z&to=2026-12-23T00:00:00Z",
            [("1002", "0044123"), ("09123334444", "02155550000"), ("1001", "+989121234567")],
        ),
        (
            "from=2026-12-22T03:30:00%2B03:30&to=2026-12-22T14:30:00%2B03:30",
            [("1001", "+989121234567")],
        ),
    ],
)
def test_filters(client, query, expected):
    admin = login(client, "admin")
    assert ids(admin.get(f"/api/cdr?{query}")) == expected


@pytest.mark.parametrize(
    "query",
    [
        "extension=abc",
        "number=12a",
        "direction=sideways",
        "result=ok",
        "from=yesterday",
        "menu=2000.*",
        "menu=2000%0A",
    ],
)
def test_invalid_filters(client, query):
    admin = login(client, "admin")
    assert admin.get(f"/api/cdr?{query}").status_code == 422


def test_paging(client):
    admin = login(client, "admin")
    body = admin.get("/api/cdr?page=2&page_size=2").json()
    assert body["total"] == 5 and body["page"] == 2 and len(body["items"]) == 2
    assert body["items"][0]["to_number"] == "+989121234567"


def test_summary(client):
    admin = login(client, "admin")
    resp = admin.get("/api/cdr/summary?from=2026-12-22T00:00:00Z&to=2026-12-23T00:00:00Z")
    assert resp.json() == {
        "total": 3,
        "answered": 1,
        "inbound": 1,
        "outbound": 2,
        "internal": 0,
        "inbound_missed": 1,
        "unknown": 0,
        "service": 0,
        "inbound_answered": 0,
        "outbound_answered": 1,
    }


async def _only(*records: dict) -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE cdr"))
        for r in records:
            await conn.execute(insert(CallRecord).values(**r))
    await engine.dispose()


def _record(disposition: str, seconds: int, phone: str = "", **more) -> dict:
    """As Asterisk writes them (seen in real calls): taken by the PBX at once."""
    return {
        "linkedid": "X",
        "start": t(22, 10),
        "answer": t(22, 10),
        "end": t(22, 10, 0, seconds),
        "billsec": seconds,
        "disposition": disposition,
        "dstchannel": f"PJSIP/{phone}-0000000a" if phone else "",
        "rpbx_direction": "inbound",
        "rpbx_from": "0912",
        "rpbx_to": "2200",
    } | more


PICKED_UP_AT = int(t(22, 10, 0, 12).timestamp())


@pytest.mark.parametrize(
    ("records", "result", "talk", "extension"),
    [
        # hung up in a menu, or in a queue without a free member: no phone was rung
        ([_record("ANSWERED", 9, rpbx_ivr="2000")], "no-answer", 0, ""),
        # hung up in the queue while 1006 was ringing
        ([_record("NO ANSWER", 9, "1006", rpbx_ivr="2200")], "no-answer", 0, "1006"),
        # two members did not pick up, then the caller waited alone for a long time
        (
            [
                _record("NO ANSWER", 5, "1006", rpbx_ivr="2200"),
                _record("NO ANSWER", 6, "1007", rpbx_ivr="2200"),
                _record("ANSWERED", 55, rpbx_ivr="2200"),
            ],
            "no-answer",
            0,
            "1007",
        ),
        # waited 12 s, then a member took it: the long wait alone does not count more
        (
            [
                _record("ANSWERED", 55, rpbx_ivr="2200"),
                _record("ANSWERED", 20, "1006", rpbx_ivr="2200", rpbx_picked_up=PICKED_UP_AT),
            ],
            "answered",
            8,
            "1006",
        ),
        # the same before v0.9: a person did answer; Asterisk's own talk time stays
        ([_record("ANSWERED", 20, "1006", rpbx_ivr="2200")], "answered", 20, "1006"),
        # after a transfer the record still holds the first pick-up
        (
            [
                _record(
                    "ANSWERED",
                    30,
                    "1002",
                    answer=t(22, 10, 0, 25),
                    rpbx_picked_up=PICKED_UP_AT,
                )
            ],
            "answered",
            5,
            "1002",
        ),
        # menu, busy extension
        (
            [
                _record("BUSY", 4, "1003", rpbx_ivr="2000:1"),
                _record("ANSWERED", 5, rpbx_ivr="2000"),
            ],
            "busy",
            0,
            "1003",
        ),
        # not answered, then voicemail
        (
            [
                _record("NO ANSWER", 30, "1004", answer=None, billsec=0),
                _record("ANSWERED", 20, rpbx_result="voicemail"),
            ],
            "voicemail",
            20,
            "",
        ),
        ([_record("ANSWERED", 7, rpbx_direction="internal", rpbx_to="600")], "service", 7, ""),
        ([_record("ANSWERED", 7, rpbx_direction="internal", rpbx_to="*97")], "service", 7, ""),
        # nothing says who or what took it
        ([_record("ANSWERED", 7)], "unknown", 0, ""),
    ],
)
def test_result_says_whether_a_person_picked_up(client, records, result, talk, extension):
    asyncio.run(_only(*records))
    admin = login(client, "admin")
    [call] = admin.get("/api/cdr").json()["items"]
    assert (call["result"], call["talk"], call["extension"]) == (result, talk, extension)
    assert (call["answer"] is None) == (result in ("no-answer", "busy", "unknown"))
    assert admin.get(f"/api/cdr?result={result}").json()["total"] == 1
    summary = admin.get("/api/cdr/summary").json()
    assert summary["answered"] == (result == "answered")
    assert summary["unknown"] == (result == "unknown")
    if result == "unknown":
        assert summary["inbound_missed"] == 0
    assert f",{result}," in admin.get("/api/cdr/export.csv").text


def test_old_queue_events_are_deleted_too(client):
    async def run() -> list[str]:
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            await db.execute(text("TRUNCATE queue_log"))
            for name, day in (("old", datetime(2025, 11, 1, tzinfo=UTC)), ("new", t(20, 1))):
                db.add(QueueEvent(time=day, callid=name, event="ENTERQUEUE"))
            await db.commit()
            await cr.delete_old(db, now=t(23, 0))
            left = list(await db.scalars(select(QueueEvent.callid)))
        await engine.dispose()
        return left

    assert asyncio.run(run()) == ["new"]


def test_csv_export(client):
    admin = login(client, "admin")
    resp = admin.get("/api/cdr/export.csv?direction=outbound&tz=Asia/Tehran")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    lines = resp.content.decode("utf-8-sig").splitlines()
    assert lines[0] == (
        "start,answer,end,direction,from,to,extension,trunk,result,duration_seconds,"
        "talk_seconds,menus"
    )
    assert len(lines) == 3
    # Local time, and a number starting with + cannot run as a spreadsheet formula.
    assert lines[2] == (
        "2026-12-22T13:30:00+03:30,2026-12-22T13:30:05+03:30,2026-12-22T13:31:05+03:30,"
        "outbound,1001,'+989121234567,1001,sim,answered,65,60,"
    )
    inbound = admin.get("/api/cdr/export.csv?menu=2000").content.decode("utf-8-sig")
    assert inbound.splitlines()[1].endswith(",no-answer,20,0,2000(1) > 2001(-)")
    assert (
        admin.get("/api/cdr/export.csv?tz=Mars/Base").json()["error"]["code"]
        == "cdr.invalid_timezone"
    )


def test_operator_reads_only(client):
    oper = login(client, "oper")
    assert oper.get("/api/cdr").status_code == 200
    assert oper.get("/api/cdr/summary").status_code == 200
    assert oper.get("/api/cdr/export.csv").status_code == 200
    assert oper.get("/api/settings/call-records").json() == {"retention_days": 365}
    resp = oper.put("/api/settings/call-records", json={"retention_days": 90})
    assert resp.status_code == 403
    client.post("/api/auth/logout")
    client.cookies.clear()
    assert client.get("/api/cdr").status_code == 401


def test_retention_setting_and_cleanup(client):
    admin = login(client, "admin")
    resp = admin.put("/api/settings/call-records", json={"retention_days": 10})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "cdr.invalid_retention"
    resp = admin.put("/api/settings/call-records", json={"retention_days": 400})
    assert resp.json() == {"retention_days": 400}
    entries = asyncio.run(_query(select(AuditLog).where(AuditLog.target == "call-records")))
    assert entries[0].details == {"retention_days": {"from": 365, "to": 400}}

    async def cleanup(now: datetime) -> int:
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            deleted = await cr.delete_old(db, now=now)
        await engine.dispose()
        return deleted

    # 400 days: the record from 2025-11-01 is 417 days old on 2026-12-22.
    assert asyncio.run(cleanup(t(22, 12))) == 1
    assert admin.get("/api/cdr").json()["total"] == 4
    assert asyncio.run(cleanup(t(22, 12))) == 0


def test_days_are_those_of_the_pbx(client):
    """The panel sends days; the server knows when they start there, not the browser."""
    admin = login(client, "admin")
    late = datetime(2026, 12, 22, 21, 0, tzinfo=UTC)  # 23 December, 00:30 in Tehran
    asyncio.run(_only(_record("ANSWERED", 5, "1001", start=late)))
    count = lambda q: admin.get(f"/api/cdr?{q}").json()["total"]  # noqa: E731
    assert count("first_day=2026-12-23&last_day=2026-12-23") == 1
    assert count("first_day=2026-12-22&last_day=2026-12-22") == 0
    assert count("last_day=2026-12-22") == 0 and count("first_day=2026-12-23") == 1
    assert admin.get("/api/cdr?first_day=1000-01-01").status_code == 422
    # The CSV file too, unless another time zone is asked for.
    assert "2026-12-23T00:30:00+03:30" in admin.get("/api/cdr/export.csv").text


def test_calls_to_the_pbx_itself_are_counted_apart(client):
    admin = login(client, "admin")
    inside = {"rpbx_direction": "internal"}
    refused = {"rpbx_to": "*77", "rpbx_result": "denied"}
    asyncio.run(
        _only(
            _record("ANSWERED", 5, "1001", linkedid="a", **inside),
            _record("ANSWERED", 9, linkedid="b", rpbx_to="600", **inside),
            _record("ANSWERED", 1, linkedid="c", **inside, **refused),
        )
    )
    counts = admin.get("/api/cdr/summary").json()
    assert (counts["total"], counts["internal"], counts["answered"]) == (1, 1, 1)
    assert counts["service"] == admin.get("/api/cdr?result=service").json()["total"] == 2
    assert admin.get("/api/cdr?result=denied").json()["total"] == 0
    assert admin.get("/api/cdr").json()["total"] == 3

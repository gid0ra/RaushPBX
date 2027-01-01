"""Reports against real PostgreSQL: totals per day, hour, extension and queue, and Excel files."""

import asyncio
import io
from datetime import UTC, datetime, timedelta

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx.call_records import DIRECTIONS, RESULTS
from rpbx.db import make_engine
from rpbx.excel import texts
from rpbx.main import create_app
from rpbx.models import CallQueue, CallRecord, Extension, QueueEvent
from rpbx.report_slots import ReportSlots

from .conftest import TEST_DATABASE_URL
from .test_trunks_integration import _clean, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

PERIOD = "from=2026-12-01&to=2026-12-31"


def t(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)


def leg(call: str, start: datetime, disposition: str, phone: str = "", talk: int = 0, **more):
    return {
        "linkedid": call,
        "uniqueid": call,
        "start": start,
        "answer": start if talk else None,
        "end": start + timedelta(seconds=talk + 5),
        "billsec": talk,
        "disposition": disposition,
        "dstchannel": f"PJSIP/{phone}-0000000a" if phone else "",
    } | {f"rpbx_{k}": v for k, v in more.items()}


INBOUND = {"direction": "inbound", "from": "0912", "to": "021555", "trunk": "trunk-sim"}
GROUP = {"direction": "internal", "from": "1009", "to": "2100", "extension": "1009", "ivr": "2100"}

LEGS = [
    # Tuesday 22 December, 10:00 UTC = 13:30 in Tehran: 1001 talks to 1002 for 30 s
    leg("A", t(22, 10), "ANSWERED", "1002", 30, direction="internal", **{"from": "1001"},
        to="1002", extension="1001"),
    # 21:00 UTC is the next day in Tehran; 1002 does not take an outside call
    leg("B", t(22, 21), "NO ANSWER", "1002", extension="1002", **INBOUND),
    # a group call: 1003 and 1004 ring, 1004 takes it
    leg("C", t(23, 6), "NO ANSWER", "1003", **GROUP),
    leg("C", t(23, 6), "ANSWERED", "1004", 40, **GROUP),
    # a group call nobody takes: 1003 rings twice
    leg("D", t(23, 7), "NO ANSWER", "1003", **GROUP),
    leg("D", t(23, 7), "NO ANSWER", "1003", **GROUP),
    leg("D", t(23, 7), "NO ANSWER", "1004", **GROUP),
    # the phone of 1005 is away: no channel, but its call was missed
    leg("E", t(23, 8), "FAILED", direction="internal", **{"from": "1001"}, to="1005",
        extension="1001"),
    # voicemail check: a call to the PBX itself
    leg("F", t(23, 9), "ANSWERED", talk=20, direction="internal", **{"from": "1001"}, to="*97",
        extension="1001"),
    # hung up in a menu, without a phone
    leg("G", t(24, 6), "ANSWERED", talk=9, ivr="2000", **INBOUND),
    # outside call
    leg("H", t(24, 7), "ANSWERED", "", 60, direction="outbound", **{"from": "1001"}, to="0912",
        extension="1001", trunk="trunk-sim") | {"dstchannel": "PJSIP/trunk-sim-0000000b"},
    # refused: not a missed call of anyone
    leg("I", t(24, 8), "NO ANSWER", direction="outbound", **{"from": "1002"}, to="0044",
        extension="1002", result="denied"),
    # an outside caller with a number like a formula
    leg("J", t(24, 9), "BUSY", "1002", extension="1002", **INBOUND | {"from": "=1+1"}),
    # other month
    leg("K", datetime(2026, 11, 30, 20, tzinfo=UTC), "BUSY", "1002", extension="1002", **INBOUND),
]  # fmt: skip


def event(call: str, when: datetime, name: str, *data: str, **more) -> dict:
    return {
        "callid": call,
        "time": when,
        "queuename": "rpbx-2200",
        "agent": "NONE",
        "event": name,
    } | {f"data{i}": v for i, v in enumerate(data, 1)} | more  # fmt: skip


EVENTS = [
    event("C", t(23, 6), "ENTERQUEUE", "", "0912", "1"),
    event("C", t(23, 6, 0, 10), "CONNECT", "10", "x", "4", agent="1004"),
    event("C", t(23, 6, 1), "COMPLETECALLER", "10", "50", "1"),
    event("D", t(23, 7), "ENTERQUEUE", "", "0913", "1"),
    # as written when the database came up after Asterisk
    event("D", t(23, 7, 0, 20), "CONNECT", data="20|x|3", agent="1004") | {"data1": None},
    event("F", t(23, 8), "ENTERQUEUE", "", "0914", "1"),
    event("F", t(23, 8, 1, 35), "ABANDON", "1", "1", "95"),
    event("G", t(23, 9), "ENTERQUEUE", "", "0915", "1"),
    event("G", t(23, 9, 1), "EXITWITHTIMEOUT", "1", "1", "60"),
    event("NONE", t(23, 9), "QUEUESTART", queuename="NONE"),
]


async def _fill() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE cdr, queue_log"))
        for values in LEGS:
            await conn.execute(insert(CallRecord).values(**values))
        for values in EVENTS:
            await conn.execute(insert(QueueEvent).values(**values))
        await conn.execute(
            insert(Extension).values(number="1002", display_name="سارا", secret_enc="x")
        )
        await conn.execute(insert(CallQueue).values(number="2200", name="=Sales", members=[]))
    await engine.dispose()


@pytest.fixture
def admin(settings):
    with TestClient(create_app(settings)) as client:
        asyncio.run(_fill())
        yield login(client, "admin")


def report(client, period: str = PERIOD) -> dict:
    resp = client.get(f"/api/reports/calls?{period}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_totals_agree_with_the_call_list(admin):
    body = report(admin)
    window = {"from": body["start"], "to": body["end"]}
    assert body["totals"] == admin.get("/api/cdr/summary", params=window).json()
    assert body["totals"]["total"] == admin.get("/api/cdr", params=window).json()["total"] - 1 == 9
    assert body["totals"]["service"] == 1  # *97: in the list, but in no other count
    for key, value in body["totals"].items():
        assert sum(d[key] for d in body["days"]) == value, key
        assert sum(h[key] for h in body["hours"]) == value, key


def test_days_and_hours_are_those_of_the_pbx(admin):
    body = report(admin)
    assert body["timezone"] == "Asia/Tehran" and body["start"] == "2026-12-01T00:00:00+03:30"
    assert len(body["days"]) == 31  # days without calls are in the list
    assert {d["date"][-2:]: d["total"] for d in body["days"] if d["total"]} == {
        "22": 1,
        "23": 4,  # with the call of 22 December, 21:00 UTC
        "24": 4,
    }
    first = body["hours"][0]
    assert (first["weekday"], first["hour"], first["total"]) == (2, 13, 1)  # Tuesday 13:30
    assert (3, 0) in {(h["weekday"], h["hour"]) for h in body["hours"]}


def test_extensions(admin):
    rows = {e.pop("number"): e for e in report(admin)["extensions"]}
    keys = ("made", "made_answered", "received", "missed", "talk")
    assert {n: tuple(e[k] for k in keys) for n, e in rows.items()} == {
        "1001": (3, 2, 0, 0, 90),  # without the call to *97
        "1002": (1, 0, 1, 2, 30),
        "1003": (0, 0, 0, 1, 0),  # not the call 1004 took, and call D once
        "1004": (0, 0, 1, 1, 40),
        "1005": (0, 0, 0, 1, 0),
        "1009": (2, 1, 0, 0, 40),
    }
    assert rows["1002"]["name"] == "سارا" and rows["1001"]["name"] == ""


def test_queues(admin):
    body = report(admin)
    assert body["queues"] == [
        {
            "number": "2200",
            "name": "=Sales",
            "entered": 4,
            "answered": 2,
            "abandoned": 1,
            "left": 1,
            "unfinished": 0,
            "refused": 0,
            "in_target": 1,  # 10 s; exactly 20 s is too late
            "wait_average": 15,
            "wait_longest": 95,
        }
    ]
    assert body["queues_since"].startswith("2026-12-23T06:00:00")


def test_a_period_without_calls(admin):
    body = report(admin, "from=2026-10-01&to=2026-10-01")
    assert body["totals"]["total"] == 0 and len(body["days"]) == 1
    assert body["hours"] == body["extensions"] == body["queues"] == []


@pytest.mark.parametrize(
    ("period", "code"),
    [
        ("from=2026-12-02&to=2026-12-01", "report.invalid_period"),
        ("from=0001-01-01&to=0001-01-02", "report.invalid_period"),
        ("from=2025-01-01&to=2026-12-01", "report.period_too_long"),
    ],
)
def test_periods_that_are_refused(admin, period, code):
    for path in ("calls", "calls.xlsx"):
        resp = admin.get(f"/api/reports/{path}?{period}")
        assert resp.status_code == 422 and code in resp.text


def book(resp) -> openpyxl.Workbook:
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-disposition"].endswith('.xlsx"')
    return openpyxl.load_workbook(io.BytesIO(resp.content))


def test_call_list_as_excel(admin):
    sheet = book(admin.get("/api/cdr/export.xlsx?lang=fa&from=2026-12-01T00:00:00Z")).active
    assert sheet.sheet_view.rightToLeft and sheet.title == texts("fa")["calls.sheet"]
    rows = list(sheet.iter_rows())
    assert [c.value for c in rows[0]][:4] == ["شروع (میلادی)", "شروع (شمسی)", "جهت", "از"]
    assert len(rows) == 11
    newest, oldest = rows[1], rows[-1]
    # A number that looks like a formula stays text, also with its first character.
    assert newest[3].value == "=1+1" and newest[3].data_type == "s"
    assert rows[2][4].value == "0044" and rows[2][4].data_type == "s"
    assert oldest[0].value == datetime(2026, 12, 22, 13, 30) and oldest[0].is_date
    assert oldest[1].value == "1405/10/01 13:30:00"
    assert oldest[2].value == "داخلی" and oldest[7].value == "پاسخ داده شد"
    assert oldest[9].value == 30
    # The filter of the list counts here too.
    few = book(admin.get("/api/cdr/export.xlsx?direction=outbound")).active
    assert few.max_row == 3 and few["A1"].value == "Start (Gregorian)"


def test_report_as_excel(admin):
    file = book(admin.get(f"/api/reports/calls.xlsx?{PERIOD}&lang=en"))
    assert file.sheetnames == [
        "Summary",
        "Charts",
        "Days",
        "Busy hours",
        "Extensions",
        "Queues",
        "Queue members",
        "Answer rate by week",
        "Answer rate by month",
        "Answered in time",
        "Length of conversations",
        "Comparison of members",
        "Hours of the week",
    ]
    summary = {r[0]: r[1:] for r in file["Summary"].iter_rows(values_only=True)}
    assert summary["Days"] == ("2026-12-01 - 2026-12-31", "2026-10-31 - 2026-11-30")
    # Records begin inside the period before: "no data", not a number that is too small.
    assert summary["Calls"] == (9, "No data") and summary["Queues: Entered"] == (4, "No data")
    days = list(file["Days"].iter_rows(values_only=True))
    assert len(days) == 32 and days[22][:3] == (datetime(2026, 12, 22), "1405/10/01", 1)
    assert file["Extensions"]["A2"].value == "1001"
    assert file["Queues"]["B2"].value == "=Sales" and file["Queues"]["B2"].data_type == "s"


def test_operator_may_read_reports_and_strangers_may_not(admin, settings):
    with TestClient(create_app(settings)) as other:
        for path in ("reports/calls", "reports/calls.xlsx"):
            assert other.get(f"/api/{path}?{PERIOD}").status_code == 401
        assert other.get("/api/cdr/export.xlsx").status_code == 401
        report(login(other, "oper"))


def test_every_period_gets_a_plan_of_its_own(admin):
    """After five uses on a connection PostgreSQL would take one plan for all periods, and a
    summary that needs 0.3 seconds then took 20."""

    async def mode() -> str:
        engine = make_engine(TEST_DATABASE_URL)
        async with AsyncSession(engine) as db:
            await ReportSlots()._prepare(db)
            found = await db.scalar(text("SELECT current_setting('plan_cache_mode')"))
        await engine.dispose()
        return found

    assert asyncio.run(mode()) == "force_custom_plan"


def test_texts_are_complete():
    en, fa = texts("en"), texts("fa")
    assert en.keys() == fa.keys() and all(en.values()) and all(fa.values())
    assert {f"direction.{d}" for d in DIRECTIONS} | {f"result.{r}" for r in RESULTS} <= en.keys()

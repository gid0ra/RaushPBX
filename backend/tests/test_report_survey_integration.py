"""Customer satisfaction in the report: which calls count, averages from all scores, every number
leads to its calls, and low scores that are taken care of by two people at the same time."""

import asyncio
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text

from rpbx import call_records
from rpbx.db import make_engine, make_sessionmaker
from rpbx.excel import texts
from rpbx.main import create_app
from rpbx.models import AuditLog, CallQueue, CallRecord, QueueEvent, SurveyFollowUp

from .conftest import TEST_DATABASE_URL
from .test_report_charts_integration import charts
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

PERIOD = "from=2026-12-14&to=2026-12-20"
DAYS = {"first_day": "2026-12-14", "last_day": "2026-12-20"}
MOVED = "BLINDTRANSFER"
ON, SURVEY = "RPBXSURVEYON", "RPBXSURVEY"

# name, day, caller, [(queue, member, events after CONNECT)]
CALLS = [
    ("A1", 14, "0911", [("2200", "1001", [ON, (SURVEY, "5")])]),
    ("A2", 14, "0912", [("2200", "1001", [ON, (SURVEY, "4")])]),
    ("A3", 15, "0913", [("2200", "1001", [ON, (SURVEY, "4")])]),
    ("B1", 16, "0914", [("2200", "1002", [ON, (SURVEY, "1")])]),
    ("B2", 16, "0915", [("2201", "1002", [ON, (SURVEY, "2")])]),
    ("N1", 16, "0916", [("2200", "1001", [ON, (SURVEY, "none")])]),  # no key
    ("N2", 16, "0917", [("2200", "1002", [ON])]),  # the caller hung up first
    ("T1", 17, "0918", [("2200", "1001", [ON, MOVED])]),
    # Passed on to another queue with a survey: the agent there is judged, and the call counts once.
    ("T2", 17, "0919", [("2200", "1001", [ON, MOVED]), ("2201", "1003", [ON, (SURVEY, "3")])]),
    # Back in the same queue after a transfer.
    ("T3", 17, "0920", [("2200", "1001", [ON, MOVED, "CONNECT", ON])]),
    ("O1", 18, "1009", [("2200", "1001", [])]),  # from an extension, or switched off
    ("X1", 5, "0921", [("2200", "1001", [ON, (SURVEY, "1")])]),  # a week before
    ("X2", 6, "0922", [("2200", "1001", [ON, (SURVEY, "2")])]),
]


async def _fill() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE cdr, queue_log, survey_follow_ups"))
        for name, day, caller, visits in CALLS:
            start = datetime(2026, 12, day, 9, tzinfo=UTC)
            await conn.execute(
                insert(CallRecord).values(
                    linkedid=name, uniqueid=name, start=start, answer=start,
                    end=start + timedelta(seconds=60), billsec=60, disposition="ANSWERED",
                    dstchannel="PJSIP/1001-1", rpbx_direction="inbound", rpbx_from=caller,
                    rpbx_to="2200", rpbx_ivr="2200",
                )
            )  # fmt: skip
            second = 0
            for queue, member, more in visits:
                for event in ["ENTERQUEUE", "CONNECT", *more]:
                    event, score = event if isinstance(event, tuple) else (event, None)
                    second += 1
                    await conn.execute(
                        insert(QueueEvent).values(
                            time=start + timedelta(seconds=second), callid=name, agent=member,
                            queuename=f"rpbx-{queue}", event=event, data1=score,
                        )
                    )  # fmt: skip
        await conn.execute(insert(CallQueue).values(number="2200", name="Sales", members=[]))
    await engine.dispose()


@pytest.fixture
def admin(settings):
    with TestClient(create_app(settings)) as client:
        asyncio.run(_fill())
        yield login(client, "admin")


def report(client, more: str = "", period: str = PERIOD) -> dict:
    resp = client.get(f"/api/reports/survey?{period}{more}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def listed(client, **params) -> int:
    resp = client.get("/api/cdr", params=DAYS | {"queue": "any", "counted": True} | params)
    assert resp.status_code == 200, resp.text
    return resp.json()["total"]


def test_which_calls_count(admin):
    body = report(admin)
    counts = {k: body[k] for k in ("asked", "scored", "transferred", "off", "low_total")}
    assert counts == {"asked": 9, "scored": 6, "transferred": 1, "off": 1, "low_total": 2}
    # From all scores: (5+4+4+1+2+3) / 6. The average of the three agents would be 2.94.
    assert body["average"] == pytest.approx(19 / 6)
    assert {s["score"]: s["count"] for s in body["scores"]} == {5: 1, 4: 2, 3: 1, 2: 1, 1: 1}
    members = {m["number"]: (m["asked"], m["scored"], m["average"]) for m in body["members"]}
    assert members == {
        "1001": (5, 3, pytest.approx(13 / 3)), "1002": (3, 2, 1.5), "1003": (1, 1, 3.0),
    }  # fmt: skip
    assert sum(m["asked"] for m in body["members"]) == body["asked"]


@pytest.mark.parametrize("queue", ["", "2200", "2201"])
def test_every_number_leads_to_its_calls(admin, queue):
    body = report(admin, f"&queue={queue}")
    of = {"queue": queue or "any"}
    for kind in ("asked", "scored", "transferred", "off"):
        assert body[kind] == listed(admin, survey=kind, **of), kind
    assert body["low_total"] == listed(admin, survey="low", **of) == len(body["low"])
    for s in body["scores"]:
        assert s["count"] == listed(admin, survey=str(s["score"]), **of)
    for m in body["members"]:
        who = of | {"member": m["number"]}
        assert m["asked"] == listed(admin, survey="asked", **who)
        assert m["scored"] == listed(admin, survey="scored", **who)
    for low in body["low"]:
        [call] = admin.get("/api/cdr", params=DAYS | of | {"score_id": low["event_id"]}).json()[
            "items"
        ]
        assert call["from_number"] == low["caller"]
        assert [s["score"] for s in call["scores"]] == [low["score"]]


def test_one_queue(admin):
    sales, other = report(admin, "&queue=2200"), report(admin, "&queue=2201")
    # T2 left this queue with a transfer and was judged in the other one.
    assert (sales["asked"], sales["transferred"], sales["off"]) == (7, 2, 1)
    assert sales["average"] == pytest.approx(14 / 4)
    assert (other["asked"], other["scored"], other["average"]) == (2, 2, 2.5)


def test_trend_has_gaps_and_is_made_of_all_scores(admin):
    body = report(admin, "&scale=weeks")
    spans = {s["first"]: s for s in body["spans"]}
    assert len(spans) == 8
    last, before, empty = (spans[d] for d in ("2026-12-14", "2026-11-30", "2026-12-07"))
    assert (last["scored"], last["asked"]) == (body["scored"], body["asked"])
    assert last["average"] == body["average"]
    assert (before["scored"], before["average"]) == (2, 1.5)
    assert (empty["scored"], empty["average"]) == (0, None)
    [month] = [s for s in report(admin, "&scale=months")["spans"] if s["first"] == "2026-12-01"]
    assert month["scored"] == 8 and month["average"] == pytest.approx((19 + 3) / 8)


def test_no_survey_in_the_period(admin):
    body = report(admin, period="from=2026-12-07&to=2026-12-13")
    assert body["average"] is None and body["asked"] == 0 and body["members"] == []
    assert body["since"].startswith("2026-12-05")


def test_two_people_take_care_of_the_same_score(admin):
    first = report(admin)["low"][0]
    path = f"/api/reports/survey/scores/{first['event_id']}"
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda _: admin.put(path, json={"done": True}), range(6)))
    assert {a.status_code for a in answers} == {200}
    assert len({a.text for a in answers}) == 1 and answers[0].json()["done_by"] == "admin"
    body = report(admin)
    assert body["low_done"] == 1 and body["low_total"] == 2
    # The open one comes first now.
    assert [bool(x["done_at"]) for x in body["low"]] == [False, True]
    assert admin.put(path, json={"done": False}).json() == {"done_at": None, "done_by": None}
    assert admin.put(path, json={"done": False}).status_code == 200
    rows = asyncio.run(
        _query(select(AuditLog).where(AuditLog.action == "survey.follow_up").order_by(AuditLog.id))
    )
    assert [r.details for r in rows] == [{"done": True}, {"done": False}]


def test_only_low_scores_can_be_marked_and_not_by_operators(admin):
    good = admin.get("/api/cdr", params=DAYS | {"queue": "any", "survey": "5"}).json()["total"]
    assert good == 1
    ids = asyncio.run(_query(select(QueueEvent).where(QueueEvent.agent == "1001")))
    for event in [*ids, None]:
        if event and event.event == SURVEY and event.data1 in ("1", "2"):
            continue
        number = event.id if event else 2**62
        resp = admin.put(f"/api/reports/survey/scores/{number}", json={"done": True})
        assert (resp.status_code, resp.json()["error"]["code"]) == (404, "report.no_low_score")
    low = report(admin)["low"][0]["event_id"]
    oper = login(admin, "oper")
    assert report(oper)["low_total"] == 2
    assert oper.put(f"/api/reports/survey/scores/{low}", json={"done": True}).status_code == 403


def test_the_mark_goes_with_the_call(admin):
    for low in report(admin)["low"]:
        admin.put(f"/api/reports/survey/scores/{low['event_id']}", json={"done": True})

    async def run() -> tuple[int, int]:
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            await call_records.delete_old(db, now=datetime(2026, 12, 15, tzinfo=UTC))
            kept = len(list(await db.scalars(select(SurveyFollowUp))))
            await call_records.delete_old(db, now=datetime(2028, 12, 17, tzinfo=UTC))
            left = len(list(await db.scalars(select(SurveyFollowUp))))
        await engine.dispose()
        return kept, left

    assert asyncio.run(run()) == (2, 0)


@pytest.mark.parametrize("lang", ["en", "fa"])
def test_excel(admin, lang):
    resp = admin.get(f"/api/reports/calls.xlsx?{PERIOD}&lang={lang}")
    words = texts(lang)
    found = charts(resp.content)
    names = ("report.survey", "report.survey_weeks", "report.survey_months")
    assert {words[k] for k in names} <= found.keys()
    book = openpyxl.load_workbook(io.BytesIO(resp.content), data_only=True)

    def rows(key: str) -> list:
        return list(book[words[key]].iter_rows(min_row=2, values_only=True))

    body = report(admin)
    assert rows("report.survey") == [(1, 1), (2, 1), (3, 1), (4, 2), (5, 1)]
    people = [(r[0], r[2], r[3], r[5]) for r in rows("report.survey_members")]
    assert people == [
        (m["number"], m["asked"], m["scored"], pytest.approx(m["average"])) for m in body["members"]
    ]
    assert {r[6] for r in rows("report.survey_members")} == {words["note.few"]}
    assert [r[0] for r in rows("report.survey_low")] == [x["score"] for x in body["low"]]
    weeks = report(admin, f"&lang={lang}")["spans"]
    averages = [r[6] for r in rows("report.survey_weeks")]
    assert averages == [s["average"] and pytest.approx(s["average"]) for s in weeks]


def test_excel_without_a_survey(admin):
    resp = admin.get("/api/reports/calls.xlsx?from=2025-01-01&to=2025-01-31&lang=en")
    book = openpyxl.load_workbook(io.BytesIO(resp.content))
    assert texts("en")["report.survey"] not in book.sheetnames

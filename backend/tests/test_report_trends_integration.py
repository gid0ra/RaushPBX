"""Charts of the manager's report: the same numbers as the other pages, and as the call list."""

import pytest
from fastapi.testclient import TestClient

from rpbx.main import create_app

from .test_report_details_integration import PERIOD, admin, get, listed  # noqa: F401
from .test_trunks_integration import _clean, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration
# ruff: noqa: F811


def trends(client, queue: str = "") -> dict:
    resp = client.get(f"/api/reports/trends?{PERIOD}&queue={queue}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def rates(client, **params) -> dict:
    resp = client.get("/api/reports/rates", params={"to": "2026-12-24"} | params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def check(client, body: dict, entered: dict, answered: dict, queue: str) -> None:
    """Every number against the call list: ``entered`` and ``answered`` are its filters."""
    for h in body["hours"]:
        assert h["count"] == listed(client, **entered, weekday=h["weekday"], hour=h["hour"])
    for step in body["lengths"]:
        limits = {"talk_from": step["start"]}
        if step["end"]:
            limits["talk_to"] = step["end"]
        assert step["count"] == listed(client, **answered, **limits), step
    in_queue = {"queue": queue, "queue_result": "answered"}
    for d in body["days"]:
        day = {"first_day": d["date"], "last_day": d["date"]}
        assert d["answered"] == listed(client, **in_queue, **day)
        assert d["in_target"] == listed(client, **in_queue, **day, wait_to=body["target"])
    for m in body["members"]:
        who = {"queue": queue, "member": m["number"]}
        assert m["answered"] == listed(client, **who)
        assert m["not_picked_up"] == listed(client, **who, member_result="not-picked-up")


def test_all_calls(admin):
    body, summary = trends(admin), get(admin, "calls")
    totals, queues = summary["totals"], summary["queue_totals"]
    assert sum(h["count"] for h in body["hours"]) == totals["inbound"]
    assert {(h["weekday"], h["hour"]): h["count"] for h in body["hours"]} == {
        (h["weekday"], h["hour"]): h["inbound"] for h in summary["hours"] if h["inbound"]
    }
    assert sum(s["count"] for s in body["lengths"]) == totals["inbound_answered"]
    assert [s["count"] for s in body["lengths"]] == [3, 2, 0, 0, 0]  # 60 s is not under a minute
    assert body["answered"] == queues["answered"] == sum(m["answered"] for m in body["members"])
    assert sum(d["in_target"] for d in body["days"]) == queues["in_target"]
    assert body["weekdays"] == {"1": 0, "2": 1, "3": 1, "4": 1, "5": 0, "6": 0, "7": 0}
    assert body["queues"] == [{"number": "2200", "name": "Sales"}, {"number": "2201", "name": ""}]
    check(
        admin, body, {"direction": "inbound"}, {"direction": "inbound", "result": "answered"}, "any"
    )


@pytest.mark.parametrize("queue", ["2200", "2201"])
def test_one_queue(admin, queue):
    body, detail = trends(admin, queue), get(admin, f"queues/{queue}")
    totals = detail["totals"]
    assert sum(h["count"] for h in body["hours"]) == totals["entered"]
    assert sum(s["count"] for s in body["lengths"]) == body["answered"] == totals["answered"]
    assert sum(d["in_target"] for d in body["days"]) == totals["in_target"]
    members = {m["number"]: (m["answered"], m["not_picked_up"]) for m in body["members"]}
    assert members == {m["number"]: (m["answered"], m["not_picked_up"]) for m in detail["members"]}
    check(admin, body, {"queue": queue}, {"queue": queue, "queue_result": "answered"}, queue)


def test_members(admin):
    rows = {m["number"]: m for m in trends(admin)["members"]}
    assert list(rows) == ["1003", "1004", "1005"]
    assert rows["1004"]["talk_average"] == 60 and rows["1004"]["ring_average"] == 4
    alone = {m["number"]: m for m in trends(admin, "2201")["members"]}
    assert list(alone) == ["1005"]


@pytest.mark.parametrize("lang", ["en", "fa"])
@pytest.mark.parametrize("scale", ["weeks", "months"])
@pytest.mark.parametrize("queue", ["", "2200"])
def test_answer_rate(admin, lang, scale, queue):
    body = rates(admin, lang=lang, scale=scale, queue=queue)
    assert len(body["spans"]) == (8 if scale == "weeks" else 12) and body["since"]
    assert sum(s["total"] for s in body["spans"]) > 0
    for s in body["spans"]:
        if queue:
            q = admin.get(f"/api/reports/queues/{queue}?from={s['first']}&to={s['last']}").json()
            expected = (q["totals"]["answered"], q["totals"]["entered"])
        else:
            c = admin.get(f"/api/reports/calls?from={s['first']}&to={s['last']}").json()["totals"]
            expected = (c["inbound_answered"], c["inbound_answered"] + c["inbound_missed"])
        assert (s["answered"], s["total"]) == expected


def test_nothing_and_nonsense(admin):
    body = admin.get("/api/reports/trends?from=2026-10-01&to=2026-10-02").json()
    assert body["hours"] == body["members"] == [] and body["answered"] == 0
    assert set(body["weekdays"].values()) == {0}  # before the first call record
    for query in ("trends?from=2026-10-02&to=2026-10-01", "rates?to=1900-01-01",
                  "rates?to=2026-10-01&scale=days", f"trends?{PERIOD}&queue=x"):  # fmt: skip
        assert admin.get(f"/api/reports/{query}").status_code == 422, query


def test_who_may_read(admin, settings):
    with TestClient(create_app(settings)) as other:
        for path in (f"trends?{PERIOD}", "rates?to=2026-12-24"):
            assert other.get(f"/api/reports/{path}").status_code == 401
        trends(login(other, "oper"))

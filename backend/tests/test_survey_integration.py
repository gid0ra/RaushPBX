"""Survey after a call in a queue: the two switches, the voice, the dialplan and the score of a call."""

import asyncio
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text

from rpbx.asterisk.render import SURVEY_SENTENCES
from rpbx.db import make_engine
from rpbx.main import create_app
from rpbx.models import AuditLog, CallRecord, QueueEvent

from .conftest import TEST_DATABASE_URL
from .test_asterisk_integration import wait_for
from .test_asterisk_unit import FakeAri
from .test_call_records_integration import _record, t
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401
from .test_voices_unit import PIECES, SENTENCES, package

pytestmark = pytest.mark.integration

QUEUE = {"number": "2200", "name": "Support", "members": ["1001"]}


@pytest.fixture
def client(settings, tmp_path):
    settings.voices_dir = str(tmp_path / "packages")
    settings.sounds_dir = str(tmp_path / "sounds")
    (tmp_path / "sounds").mkdir()
    package(tmp_path / "packages", "test-one")
    package(tmp_path / "packages", "test-two", files=[*SENTENCES, *PIECES, *SURVEY_SENTENCES])
    config = tmp_path / "config"
    config.mkdir()
    settings = settings.model_copy(
        update={"asterisk_config_dir": str(config), "asterisk_apply_debounce_seconds": 0.1}
    )
    with TestClient(create_app(settings)) as c:
        c.app.state.applier.ari = FakeAri(config)
        c.dialplan = config / "extensions_rpbx.conf"
        yield c


def _code(resp):
    return resp.status_code, resp.json()["error"]["code"]


def test_two_switches_and_the_voice(client):
    admin = login(client, "admin")
    admin.post("/api/extensions", json={"number": "1001", "display_name": "Desk"})

    def asks() -> bool:
        plan = client.dialplan.read_text() if client.dialplan.exists() else ""
        return "Queue(rpbx-2200,c,,,300,,rpbx-survey-2200)" in plan

    def settings(**change):
        return admin.put("/api/settings/calls", json=change)

    # Off, and English has no sentences of a survey: nothing can be switched on.
    now = admin.get("/api/settings/calls").json()
    assert (now["survey"], now["survey_missing"]) == (False, list(SURVEY_SENTENCES))
    assert _code(settings(survey=True)) == (409, "survey.no_voice")
    assert _code(admin.post("/api/queues", json=QUEUE | {"survey": True})) == (
        409, "survey.no_voice",
    )  # fmt: skip
    assert admin.get("/api/queues").json() == []
    assert admin.post("/api/queues", json=QUEUE).json()["survey"] is False
    assert admin.put("/api/prompts", json={"voice": "test-one"}).status_code == 200
    assert _code(admin.put("/api/queues/2200", json=QUEUE | {"survey": True})) == (
        409, "survey.no_voice",
    )  # fmt: skip

    # A voice with all sentences: it plays only with both switches.
    assert admin.put("/api/prompts", json={"voice": "test-two"}).status_code == 200
    assert admin.get("/api/settings/calls").json()["survey_missing"] == []
    assert admin.put("/api/queues/2200", json=QUEUE | {"survey": True}).json()["survey"] is True
    assert wait_for(lambda: client.dialplan.exists() and "rpbx-2200" in client.dialplan.read_text())
    assert not wait_for(asks, timeout=1)
    assert settings(survey=True).json()["survey"] is True
    assert wait_for(asks)
    # A program that does not know the switch keeps it; other settings leave the main switch.
    assert admin.put("/api/queues/2200", json=QUEUE).json()["survey"] is True
    assert settings(max_outbound_calls=3).json()["survey"] is True
    assert asks()

    # Another voice without the sentences: no survey, and the switches can still be turned off.
    assert admin.put("/api/prompts", json={"voice": "test-one"}).status_code == 200
    assert wait_for(lambda: not asks())
    now = admin.get("/api/settings/calls").json()
    assert (now["survey"], now["survey_missing"]) == (True, list(SURVEY_SENTENCES))
    assert admin.put("/api/queues/2200", json=QUEUE | {"survey": True}).status_code == 200
    assert admin.put("/api/queues/2200", json=QUEUE | {"survey": False}).json()["survey"] is False
    assert settings(survey=False).json()["survey"] is False

    rows = asyncio.run(
        _query(select(AuditLog).where(AuditLog.action == "settings.update").order_by(AuditLog.id))
    )
    changes = [r.details["survey"] for r in rows if "survey" in r.details]
    assert changes == [{"from": False, "to": True}, {"from": True, "to": False}]


def test_operators_only_read(client):
    operator = login(client, "oper")
    assert operator.get("/api/settings/calls").status_code == 200
    assert operator.put("/api/settings/calls", json={"survey": True}).status_code == 403


def _event(name: str, second: int, queue="rpbx-2200", callid="X.1", agent="1001", **data) -> dict:
    return dict(time=t(22, 10) + timedelta(seconds=second), callid=callid, queuename=queue,
                agent=agent, event=name, **data)  # fmt: skip


def _store(records: list[dict], events: list[dict]) -> None:
    async def run():
        engine = make_engine(TEST_DATABASE_URL)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE cdr, queue_log"))
            for values in records:
                await conn.execute(insert(CallRecord).values(**values))
            for values in events:
                await conn.execute(insert(QueueEvent).values(**values))
        await engine.dispose()

    asyncio.run(run())


def test_the_score_of_a_call(client):
    admin = login(client, "admin")
    talk = _record(
        "ANSWERED", 20, "1001", uniqueid="X.1", rpbx_picked_up=int(t(22, 10).timestamp())
    )
    # As Asterisk writes it: after the agent has left, the time of the survey is a record of its own.
    survey = _record("ANSWERED", 9, uniqueid="X.1", lastapp="Hangup", dcontext="rpbx-survey") | {
        "start": t(22, 10, 0, 20), "answer": t(22, 10, 0, 20), "end": t(22, 10, 0, 29),
    }  # fmt: skip
    other = _record("ANSWERED", 5, "1001", uniqueid="Y.1", linkedid="Y", rpbx_from="0913")
    possible = _event("RPBXSURVEYON", 0)

    def scores(*events):
        _store([talk, survey, other], [possible, *events])
        items = admin.get("/api/cdr").json()["items"]
        return {i["from_number"]: i for i in items}

    calls = scores(_event("RPBXSURVEY", 29, data1="5", data2="9"))
    assert calls["0912"]["scores"] == [{"queue": "2200", "member": "1001", "score": 5}]
    assert calls["0913"]["scores"] == []
    # The survey is no time of conversation.
    assert (calls["0912"]["talk"], calls["0912"]["extension"]) == (20, "1001")
    # Nor a second attempt.
    assert calls["0912"]["records"] == 1
    # No answer, and anything that is no score.
    for value in ("none", "0", "6", "55", ""):
        calls = scores(_event("RPBXSURVEY", 29, data1=value, data2="9"))
        assert calls["0912"]["scores"] == []
    # The last one of each queue.
    calls = scores(
        _event("RPBXSURVEY", 29, data1="5", data2="9"),
        _event("RPBXSURVEY", 30, data1="1", data2="9", queue="rpbx-2201", agent="1002"),
        _event("RPBXSURVEY", 31, data1="2", data2="9", agent="1003"),
    )
    assert calls["0912"]["scores"] == [
        {"queue": "2200", "member": "1003", "score": 2},
        {"queue": "2201", "member": "1002", "score": 1},
    ]

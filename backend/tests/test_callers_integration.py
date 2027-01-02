"""Who may call an extension: the API, what it protects, and what reaches the dialplan."""

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from rpbx.asterisk.apply import _callers
from rpbx.asterisk.render import RenderedCallers, RenderedPlace
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog, CallRecord, Extension, QueueEvent

from .conftest import TEST_DATABASE_URL
from .test_asterisk_integration import wait_for
from .test_asterisk_unit import FakeAri
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

SECRETARY = {"type": "extension", "target": "1002"}
RULE = {"extensions": ["1002"], "groups": ["2100"], "other": SECRETARY}


@pytest.fixture
def client(settings, tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    settings = settings.model_copy(
        update={"asterisk_config_dir": str(config), "asterisk_apply_debounce_seconds": 0.1}
    )
    with TestClient(create_app(settings)) as c:
        c.app.state.applier.ari = FakeAri(config)
        c.dialplan = config / "extensions_rpbx.conf"
        yield c


def _error(resp):
    return resp.status_code, resp.json()["error"]["code"]


@pytest.fixture
def admin(client):
    admin = login(client, "admin")
    for n in ("1001", "1002", "1003", "1004"):
        resp = admin.post("/api/extensions", json={"number": n, "display_name": f"Desk {n}"})
        assert resp.json()["callers"] is None
    group = {"number": "2100", "name": "Board", "members": ["1001", "1003"],
             "fallback": {"type": "hangup"}}  # fmt: skip
    assert admin.post("/api/ring-groups", json=group).status_code == 201
    return admin


def _set(admin, rule, number="1001"):
    return admin.patch(f"/api/extensions/{number}", json={"callers": rule})


def test_rule_is_saved_audited_and_reaches_asterisk(client, admin):
    # The extension itself is not stored: it may always call itself.
    saved = _set(admin, RULE | {"extensions": ["1002", "1001"], "outside": {"type": "allow"}})
    assert saved.status_code == 200, saved.text
    rule = saved.json()["callers"]
    assert (rule["extensions"], rule["groups"]) == (["1002"], ["2100"])
    assert rule["other"] == SECRETARY and rule["outside"]["type"] == "allow"
    # Another change leaves it; the same rule again is no change.
    assert admin.patch("/api/extensions/1001", json={"display_name": "CEO"}).json()["callers"]
    assert _set(admin, rule).status_code == 200
    audits = asyncio.run(_query(select(AuditLog.details).where(AuditLog.target == "1001")))
    changes = [d["callers"] for d in audits if d and "fields" in d and "callers" in d]
    assert len(changes) == 1 and changes[0]["from"] is None

    def may() -> list[str]:
        plan = client.dialplan.read_text() if client.dialplan.exists() else ""
        if "[rpbx-callers-1001]" not in plan:
            return []
        part = plan.split("[rpbx-callers-1001]", 1)[1].split("\n[", 1)[0]
        return [x.split(",")[0].split()[-1] for x in part.splitlines() if x.startswith("exten")]

    assert wait_for(lambda: may() == ["1001", "1002", "1003", "outside"])
    # The members of the group are those of now.
    group = {"name": "Board", "members": ["1004"], "fallback": {"type": "hangup"}}
    assert admin.put("/api/ring-groups/2100", json=group).status_code == 200
    assert wait_for(lambda: may() == ["1001", "1002", "1004", "outside"])
    assert _set(admin, None).json()["callers"] is None
    assert wait_for(lambda: may() == [])


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"extensions": ["1999"]}, "destination.unknown_extension"),
        ({"groups": ["2199"]}, "destination.unknown_group"),
        ({"extensions": ["10x"]}, "callers.invalid"),
        ({"other": {"type": "extension", "target": "1001"}}, "callers.place_self"),
        ({"other": {"type": "extension", "target": "1999"}}, "destination.unknown_extension"),
        ({"other": {"type": "extension"}}, "callers.invalid"),
        ({"other": {"type": "allow"}}, "callers.invalid"),
        ({"other": {"type": "voicemail"}}, "callers.no_voicemail"),
        ({"other": {"type": "announcement", "target": "77"}}, "callers.unknown_sound"),
        ({"outside": {"type": "voicemail"}}, "callers.no_voicemail"),
    ],
)
def test_refused_rules(admin, change, code):
    assert _error(_set(admin, RULE | change)) == (422, code)
    new = {"number": "1005", "display_name": "New", "callers": RULE | change}
    if "1001" not in str(change):
        assert _error(admin.post("/api/extensions", json=new)) == (422, code)
    assert admin.get("/api/extensions/1001").json()["callers"] is None


def test_new_extension_with_a_rule_and_who_may_set_it(client, admin):
    new = {"number": "1005", "display_name": "New", "voicemail": True,
           "callers": {"other": {"type": "voicemail"}}}  # fmt: skip
    assert admin.post("/api/extensions", json=new).json()["callers"]["other"]["type"] == "voicemail"
    # Its voicemail is needed now.
    off = admin.patch("/api/extensions/1005", json={"voicemail": False})
    assert _error(off) == (409, "callers.voicemail_needed")
    both = {"voicemail": False, "callers": {"other": {"type": "announcement"}}}
    assert admin.patch("/api/extensions/1005", json=both).status_code == 200
    operator = login(client, "oper")
    assert operator.get("/api/extensions/1005").json()["callers"] is not None
    assert _set(operator, None, "1005").status_code == 403


def test_not_in_a_queue(admin):
    queue = {"number": "2200", "name": "Help", "members": ["1001", "1003"]}
    assert admin.post("/api/queues", json=queue).status_code == 201
    resp = _set(admin, RULE)
    assert _error(resp) == (409, "callers.in_queue") and "2200" in resp.json()["error"]["message"]
    assert admin.put("/api/queues/2200", json=queue | {"members": ["1003"]}).status_code == 200
    assert _set(admin, RULE).status_code == 200
    resp = admin.put("/api/queues/2200", json=queue)
    assert _error(resp) == (422, "queue.restricted_member")
    assert admin.get("/api/queues/2200").json()["members"] == ["1003"]
    names = {e["number"]: e["limited"] for e in admin.get("/api/names").json()["extensions"]}
    assert names == {"1001": True, "1002": False, "1003": False, "1004": False}


def test_what_a_rule_names_cannot_be_deleted(admin):
    sound = admin.post("/api/sounds", json={"label": "Not today"}).json()["id"]
    rule = RULE | {
        "extensions": ["1004"],
        "outside": {"type": "announcement", "target": str(sound)},
    }
    assert _set(admin, rule).status_code == 200
    for path, code in (
        ("/api/extensions/1002", "extension.in_use"),
        ("/api/extensions/1004", "extension.in_use"),
        ("/api/ring-groups/2100", "group.in_use"),
        (f"/api/sounds/{sound}", "sound.in_use"),
    ):
        resp = admin.delete(path)
        assert _error(resp) == (409, code)
        assert "extension 1001 (who may call)" in resp.json()["error"]["message"]
    assert _set(admin, None).status_code == 200
    assert admin.delete("/api/extensions/1004").status_code == 204
    assert admin.delete(f"/api/sounds/{sound}").status_code == 204


def test_a_place_that_is_gone_becomes_an_announcement(admin):
    sound = admin.post("/api/sounds", json={"label": "Without audio"}).json()["id"]
    rule = RULE | {"groups": [], "outside": {"type": "announcement", "target": str(sound)}}
    assert _set(admin, rule).status_code == 200

    async def rendered(**off) -> RenderedCallers:
        engine = make_engine(TEST_DATABASE_URL)
        try:
            async with make_sessionmaker(engine)() as db:
                rows = (await db.scalars(select(Extension).where(Extension.enabled))).all()
                return (await _callers(db, rows))["1001"]
        finally:
            await engine.dispose()

    message = RenderedPlace("announcement")
    place = RenderedPlace("extension", "1002")
    assert asyncio.run(rendered()) == RenderedCallers(("1002",), place, message)
    assert admin.patch("/api/extensions/1002", json={"enabled": False}).status_code == 200
    assert asyncio.run(rendered()) == RenderedCallers(("1002",), message, message)


def test_the_call_record_tells_it(admin):
    now = datetime.now(UTC)

    async def calls():
        engine = make_engine(TEST_DATABASE_URL)
        async with engine.begin() as conn:
            for call, to in (("A.1", "1002"), ("B.1", "1003")):
                await conn.execute(
                    insert(CallRecord).values(
                        start=now, end=now, uniqueid=call, linkedid=call, disposition="NO ANSWER",
                        rpbx_direction="internal", rpbx_from="1004", rpbx_to=to, rpbx_extension=to,
                    )
                )  # fmt: skip
            await conn.execute(
                insert(QueueEvent).values(
                    time=now, callid="A.1", queuename="NONE", agent="1001",
                    event="RPBXREDIRECTED", data1="1002",
                )
            )  # fmt: skip
        await engine.dispose()

    asyncio.run(calls())
    items = {c["to_number"]: c["redirects"] for c in admin.get("/api/cdr").json()["items"]}
    assert items == {"1002": [{"extension": "1001", "to": "1002"}], "1003": []}

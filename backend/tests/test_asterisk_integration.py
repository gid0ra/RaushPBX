"""Config generator end to end against real PostgreSQL + Redis (Asterisk replaced by a fake)."""

import asyncio
import time

import pytest
import redis as redis_sync
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.asterisk.apply import LOCK_KEY, RELOAD_MODULES
from rpbx.asterisk.render import PJSIP_FILE
from rpbx.main import create_app
from rpbx.models import AuditLog

from .conftest import TEST_REDIS_URL
from .test_asterisk_unit import FakeAri
from .test_extensions_integration import PW, _clean, _query, _schema, as_user  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def gen_dir(tmp_path):
    return tmp_path


@pytest.fixture
def client(settings, gen_dir):
    settings = settings.model_copy(
        update={"asterisk_config_dir": str(gen_dir), "asterisk_apply_debounce_seconds": 0.2}
    )
    with TestClient(create_app(settings)) as c:
        c.app.state.applier.ari = FakeAri(gen_dir)  # before the first (debounced) apply runs
        yield c


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def settled(gen_dir):
    """The startup apply has written the files and released the lock."""

    def done():
        if not (gen_dir / PJSIP_FILE).exists():
            return False
        r = redis_sync.from_url(TEST_REDIS_URL)
        try:
            return not r.exists(LOCK_KEY)
        finally:
            r.close()

    return wait_for(done)


def pjsip(gen_dir):
    path = gen_dir / PJSIP_FILE
    return path.read_text() if path.exists() else ""


def test_extension_changes_are_applied(client, gen_dir):
    admin = as_user(client, "admin")
    ari = client.app.state.applier.ari

    assert (
        admin.post("/api/extensions", json={"number": "1010", "display_name": "Desk"}).status_code
        == 201
    )
    assert wait_for(lambda: "[1010](endpoint-internal)" in pjsip(gen_dir))
    assert wait_for(lambda: ari.loaded == {"1010"})

    admin.patch("/api/extensions/1010", json={"enabled": False})
    assert wait_for(lambda: "1010" not in pjsip(gen_dir))

    admin.patch("/api/extensions/1010", json={"enabled": True})
    admin.delete("/api/extensions/1010")
    assert wait_for(lambda: ari.loaded == set())

    actions = [a.action for a in asyncio.run(_query(select(AuditLog).order_by(AuditLog.id)))]
    assert "asterisk.apply" in actions


def test_burst_of_changes_is_one_apply(client, gen_dir):
    admin = as_user(client, "admin")
    ari = client.app.state.applier.ari
    assert settled(gen_dir)  # startup apply
    start = len(ari.reloads)
    for n in range(1100, 1105):
        admin.post("/api/extensions", json={"number": str(n), "display_name": f"E{n}"})
    assert wait_for(lambda: len(ari.loaded) == 5)
    time.sleep(0.5)
    assert len(ari.reloads) - start == len(RELOAD_MODULES)  # every module once


def test_manual_apply(client, gen_dir):
    admin = as_user(client, "admin")
    assert settled(gen_dir)
    resp = admin.post("/api/asterisk/apply")
    assert resp.status_code == 200
    assert resp.json() == {"status": "unchanged", "extensions": 0, "trunks": 0}
    resp = admin.post("/api/asterisk/apply?force=true")
    assert resp.json()["status"] == "applied"


def test_manual_apply_busy_and_failed(client, gen_dir):
    admin = as_user(client, "admin")
    assert settled(gen_dir)

    async def lock(value):
        r = aioredis.from_url(TEST_REDIS_URL)
        await (r.set(LOCK_KEY, "x") if value else r.delete(LOCK_KEY))
        await r.aclose()

    asyncio.run(lock(True))
    resp = admin.post("/api/asterisk/apply?force=true")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "asterisk.apply_busy"
    asyncio.run(lock(False))

    client.app.state.applier.ari.fail_reloads = 1
    resp = admin.post("/api/asterisk/apply?force=true")
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "asterisk.apply_failed"
    actions = [a.action for a in asyncio.run(_query(select(AuditLog)))]
    assert "asterisk.apply_failed" in actions


def test_manual_apply_permissions(client):
    assert client.post("/api/asterisk/apply").status_code == 401
    oper = as_user(client, "oper")
    assert oper.post("/api/asterisk/apply").status_code == 403


def test_apply_disabled_without_directory(settings):
    with TestClient(create_app(settings)) as c:
        admin = as_user(c, "admin")
        resp = admin.post("/api/asterisk/apply")
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "asterisk.not_configured"


def test_cli_create_extension_and_apply(settings, gen_dir):
    from rpbx.cli import CliError, build_parser, run

    def cli(*argv, **overrides):
        s = settings.model_copy(update=overrides)
        return asyncio.run(run(build_parser().parse_args(list(argv)), s))

    out = cli("create-extension", "1001", "--name", "Test 1001")
    assert "created extension 1001" in out
    assert "generator disabled" in out
    pw = out.split("sip password: ")[1].split("\n")[0]
    assert len(pw) == 24

    with pytest.raises(CliError, match="already exists"):
        cli("create-extension", "1001", "--name", "Again")
    with pytest.raises(CliError, match="between"):
        cli("create-extension", "999", "--name", "Low")

    # With the generator configured, the CLI applies itself (here Asterisk is unreachable).
    with pytest.raises(CliError, match="apply failed"):
        cli(
            "apply-asterisk",
            asterisk_config_dir=str(gen_dir),
            ari_url="http://127.0.0.1:1/ari",
        )
    assert "[1001](endpoint-internal)" not in pjsip(gen_dir)  # rolled back (file was new)


def test_trunk_changes_are_applied(client, gen_dir):
    admin = as_user(client, "admin")
    ari = client.app.state.applier.ari

    async def fake_resolve(host):
        return {"sip.example.net": ["198.51.100.7"]}.get(host, [host])

    client.app.state.applier.resolve = fake_resolve
    body = {
        "name": "prov1",
        "label": "Provider",
        "type": "registration",
        "host": "sip.example.net",
        "username": "2100",
        "password": "Prov-Pass-123",
    }
    assert admin.post("/api/trunks", json=body).status_code == 201
    assert wait_for(lambda: "type = registration" in pjsip(gen_dir))
    assert wait_for(lambda: "trunk-prov1" in ari.loaded)
    assert "permit = 198.51.100.7/32" in pjsip(gen_dir)

    admin.patch("/api/trunks/prov1", json={"enabled": False})
    assert wait_for(lambda: "trunk-prov1" not in pjsip(gen_dir))
    assert "[lan-only](+)" not in pjsip(gen_dir)

    admin.patch("/api/trunks/prov1", json={"enabled": True})
    assert wait_for(lambda: "trunk-prov1" in ari.loaded)
    admin.delete("/api/trunks/prov1")
    assert wait_for(lambda: "trunk-prov1" not in ari.loaded)


def test_inbound_routes_are_applied(client, gen_dir):
    admin = as_user(client, "admin")
    for n in ("1001", "1010"):
        admin.post("/api/extensions", json={"number": n, "display_name": f"E{n}"})
    body = {"did": "02155550000", "label": "Main", "extension": "1010"}
    assert admin.post("/api/inbound-routes", json=body).status_code == 201

    def dialplan():
        path = gen_dir / "extensions_rpbx.conf"
        return path.read_text() if path.exists() else ""

    assert wait_for(lambda: "exten => 02155550000,1," in dialplan())
    assert "Goto(rpbx-extensions,1001,1)" in dialplan()  # built-in default destination
    # A route to a disabled extension is left out; calls go to the default instead.
    admin.patch("/api/extensions/1010", json={"enabled": False})
    assert wait_for(lambda: "exten => 02155550000,1," not in dialplan())
    admin.put("/api/settings/calls", json={"inbound_default_extension": ""})
    assert wait_for(lambda: "inbound call refused: no route" in dialplan())

    # Office hours: rendered in the PBX time zone; a closed destination that is not
    # available hangs up.
    hours = {
        "name": "Office",
        "ranges": [{"days": ["sat", "sun"], "start": "08:00", "end": "16:30"}],
        "holidays": [{"date": "2027-03-21"}],
    }
    sid = admin.post("/api/schedules", json=hours).json()["id"]
    admin.put("/api/settings/calls", json={"timezone": "Asia/Kabul"})
    admin.patch("/api/extensions/1010", json={"enabled": True})
    patch = {"schedule_id": sid, "closed_destination": {"type": "extension", "target": "1001"}}
    assert admin.patch("/api/inbound-routes/02155550000", json=patch).status_code == 200
    admin.patch("/api/extensions/1001", json={"enabled": False})
    assert wait_for(lambda: " same => n(closed),Hangup()" in dialplan())
    plan = dialplan()
    assert f" same => n,Gosub(rpbx-hours-{sid},s,1)" in plan
    assert "STRFTIME(${EPOCH},Asia/Kabul,%Y%m%d)" in plan
    assert " same => n,GotoIf($[${today} = 20270321]?closed)" in plan
    assert " same => n,GotoIfTime(08:00-16:29,sun&sat,*,*,Asia/Kabul?open)" in plan


def test_public_address_is_applied(client, gen_dir):
    admin = as_user(client, "admin")
    admin.post("/api/extensions", json={"number": "1001", "display_name": "E1001"})

    def pjsip():
        path = gen_dir / "pjsip_rpbx.conf"
        return path.read_text() if path.exists() else ""

    assert wait_for(lambda: "[1001]" in pjsip())
    assert "external_media_address" not in pjsip()
    admin.put("/api/settings/network", json={"public_address": "203.0.113.7"})
    assert wait_for(lambda: "external_media_address = 203.0.113.7" in pjsip())
    admin.put("/api/settings/network", json={"public_address": ""})
    assert wait_for(lambda: "external_media_address" not in pjsip())


def test_call_waiting(client, gen_dir):
    admin = as_user(client, "admin")
    for number in ("1001", "1002"):
        body = {"number": number, "display_name": f"E{number}"}
        assert admin.post("/api/extensions", json=body).json()["call_waiting"] == "default"

    def marked(expected):
        path = gen_dir / "pjsip_rpbx.conf"
        text = path.read_text() if path.exists() else ""
        numbers = {n for n in ("1001", "1002") if f"GROUP(rpbx-ext)={n}\n" in text}
        return "[1002]" in text and numbers == expected

    assert admin.get("/api/settings/calls").json()["call_waiting"] is True
    assert wait_for(lambda: marked(set()))
    off = admin.patch("/api/extensions/1001", json={"call_waiting": "off"})
    assert off.json()["call_waiting"] == "off"
    assert wait_for(lambda: marked({"1001"}))
    # The default of the system; an extension can still say otherwise.
    assert admin.put("/api/settings/calls", json={"call_waiting": False}).status_code == 200
    assert wait_for(lambda: marked({"1001", "1002"}))
    admin.patch("/api/extensions/1001", json={"call_waiting": "on"})
    assert wait_for(lambda: marked({"1002"}))
    # Other changes of the settings leave it alone.
    kept = admin.put("/api/settings/calls", json={"max_outbound_calls": 3}).json()
    assert kept["call_waiting"] is False
    bad = admin.patch("/api/extensions/1001", json={"call_waiting": "x"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "extension.invalid_call_waiting"


def test_call_messages(client, gen_dir):
    admin = as_user(client, "admin")
    admin.post("/api/extensions", json={"number": "1001", "display_name": "E1001"})

    def plan():
        path = gen_dir / "extensions_rpbx.conf"
        return path.read_text() if path.exists() else ""

    # Without the setting (an installation from before it) nothing changes.
    assert admin.get("/api/settings/calls").json()["call_messages"] is False
    assert wait_for(lambda: "exten => 1001,1," in plan())
    assert "[rpbx-offline]" not in plan()
    assert admin.put("/api/settings/calls", json={"call_messages": True}).status_code == 200
    assert wait_for(lambda: "[rpbx-offline]\nexten => 1001,1," in plan())
    admin.put("/api/settings/calls", json={"call_messages": False})
    assert wait_for(lambda: "[rpbx-offline]" not in plan())


def test_recording_rules(client, gen_dir):
    admin = as_user(client, "admin")
    for number in ("1001", "1002"):
        body = {"number": number, "display_name": f"E{number}"}
        assert admin.post("/api/extensions", json=body).json()["recording"] == "default"
    queue = {"number": "2200", "name": "Support", "members": ["1001"]}
    assert admin.post("/api/queues", json=queue).json()["recording"] == "default"

    def text(name):
        path = gen_dir / name
        return path.read_text() if path.exists() else ""

    # Off: no phone and no call knows about recording.
    assert wait_for(lambda: "[1002]" in pjsip(gen_dir) and "2200" in text("queues_rpbx.conf"))
    assert "RPBX_RULE" not in pjsip(gen_dir)
    assert "U(rpbx-rec-picked-up)" not in text("extensions_rpbx.conf")

    changed = admin.patch("/api/extensions/1001", json={"recording": "always"})
    assert changed.json()["recording"] == "always"
    assert wait_for(lambda: "set_var = RPBX_RULE=always\n" in pjsip(gen_dir))
    assert "set_var = RPBX_RULE=default\n" in pjsip(gen_dir)
    updates = select(AuditLog).where(AuditLog.action == "extension.update")
    rows = asyncio.run(_query(updates))
    assert rows[-1].details["recording"] == {"from": "default", "to": "always"}

    put = {k: v for k, v in queue.items() if k != "number"}
    assert admin.put("/api/queues/2200", json={**put, "recording": "never"}).status_code == 200
    assert wait_for(lambda: "RPBX_RULE_QUEUE=never" in text("extensions_rpbx.conf"))
    # A program that does not know the field changes nothing.
    assert admin.put("/api/queues/2200", json=put).json()["recording"] == "never"

    for answer in (
        admin.patch("/api/extensions/1001", json={"recording": "x"}),
        admin.put("/api/queues/2200", json={**put, "recording": "x"}),
    ):
        assert answer.status_code == 422
        assert answer.json()["error"]["code"] == "recording.invalid_rule"

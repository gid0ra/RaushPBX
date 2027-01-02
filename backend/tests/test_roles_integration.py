"""Roles that an admin makes: who may give what to whom, and that nobody is locked out."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from rpbx import roles
from rpbx.auth.passwords import hash_password
from rpbx.cli import build_parser, run
from rpbx.db import make_engine, make_sessionmaker
from rpbx.db.migrate import downgrade, upgrade
from rpbx.errors import AppError
from rpbx.main import create_app
from rpbx.models import AuditLog, PanelRole, Role, User
from rpbx.permissions import GRANTABLE, ROLES

from .conftest import TEST_DATABASE_URL
from .test_auth_integration import PW, _reset, login

pytestmark = pytest.mark.integration


def _db(work):
    """Run ``work(db)`` in a session of its own and commit."""

    async def go():
        engine = make_engine(TEST_DATABASE_URL)
        try:
            async with make_sessionmaker(engine)() as db:
                out = await work(db)
                await db.commit()
                return out
        finally:
            await engine.dispose()

    return asyncio.run(go())


def _sql(*statements):
    async def work(db):
        return [await db.execute(text(s)) for s in statements]

    return _db(work)


def _user(username, role, active=True):
    async def work(db):
        db.add(
            User(username=username, password_hash=hash_password(PW), role=role, is_active=active)
        )

    _db(work)


@pytest.fixture(scope="module", autouse=True)
def _schema():
    upgrade(TEST_DATABASE_URL)


@pytest.fixture(autouse=True)
def _clean():
    asyncio.run(_reset())
    _sql("DELETE FROM roles WHERE key NOT IN ('admin', 'operator')", "DELETE FROM extensions")
    _user("admin", Role.admin)
    yield
    asyncio.run(_reset())
    _sql("DELETE FROM roles WHERE key NOT IN ('admin', 'operator')", "DELETE FROM extensions")


@pytest.fixture
def admin(client):
    assert login(client).status_code == 200
    return client


def _role(client, name, *permissions, status=201, note=""):
    resp = client.post(
        "/api/roles", json={"name": name, "note": note, "permissions": list(permissions)}
    )
    assert resp.status_code == status, resp.text
    return resp.json() if status == 201 else resp.json()["error"]["code"]


def _put(client, key, name, *permissions):
    return client.put(f"/api/roles/{key}", json={"name": name, "permissions": list(permissions)})


def _code(resp):
    return resp.status_code, resp.json()["error"]["code"]


@pytest.fixture
def other(settings):
    """Another browser."""
    with TestClient(create_app(settings)) as c:
        yield c


def _as(client, username, role):
    _user(username, role)
    assert login(client, username).status_code == 200
    return client


def _audit(action):
    async def work(db):
        return list(await db.scalars(select(AuditLog).where(AuditLog.action == action)))

    return _db(work)


def test_the_list_has_the_two_fixed_roles_first(admin):
    _role(admin, "A desk", "dashboard.view")
    body = admin.get("/api/roles").json()
    assert [r["name"] for r in body["roles"]] == ["admin", "operator", "A desk"]
    first, second, own = body["roles"]
    assert set(first["permissions"]) == ROLES["admin"] and first["users"] == 1
    assert set(second["permissions"]) == ROLES["operator"]
    assert first["fixed"] and second["fixed"] and not own["fixed"]
    assert [r["may_change"] for r in body["roles"]] == [False, False, True]
    assert set(body["grantable"]) == GRANTABLE


def test_make_change_and_delete(admin):
    made = _role(admin, "  Front   desk ", "queues.manage", note="Mornings\u200cs")
    assert made["name"] == "Front desk" and made["note"] == "Mornings\u200cs"
    assert made["permissions"] == ["queues.manage", "queues.view"]
    resp = _put(admin, made["key"], "Desk", "hours.view")
    assert resp.status_code == 200 and resp.json()["permissions"] == ["hours.view"]
    (entry,) = _audit("role.update")
    assert entry.actor == "admin"
    assert entry.details["permissions"] == {
        "from": ["queues.manage", "queues.view"],
        "to": ["hours.view"],
    }
    assert entry.details["name"] == {"from": "Front desk", "to": "Desk"}
    assert admin.delete(f"/api/roles/{made['key']}").status_code == 204
    assert _audit("role.delete")[0].details["permissions"] == ["hours.view"]
    assert _code(admin.delete(f"/api/roles/{made['key']}")) == (404, "role.not_found")


@pytest.mark.parametrize(
    ("name", "permissions", "code"),
    [
        ("", ["hours.view"], "role.invalid_name"),
        ("a<b", ["hours.view"], "role.invalid_name"),
        ("x" * 65, ["hours.view"], "role.invalid_name"),
        ("desk", [], "role.empty"),
        ("desk", ["nothing.view"], "role.invalid_permission"),
        ("desk", ["backups.restore"], "role.invalid_permission"),
        ("desk", ["recordings.listen"], "role.invalid_permission"),
    ],
)
def test_what_is_refused(admin, name, permissions, code):
    assert _role(admin, name, *permissions, status=422) == code


def test_a_name_is_there_once(admin):
    made = _role(admin, "Desk", "hours.view")
    for name in ("desk", "Admin", "OPERATOR"):
        assert _role(admin, name, "hours.view", status=409) == "role.exists"
    assert _put(admin, made["key"], "DESK", "hours.view").status_code == 200  # its own name


def test_admin_and_operator_cannot_be_changed(admin):
    for key in ("admin", "operator"):
        assert _code(_put(admin, key, "x", "hours.view")) == (409, "role.fixed")
        assert _code(admin.delete(f"/api/roles/{key}")) == (409, "role.fixed")


def test_a_used_role_stays(admin):
    made = _role(admin, "Desk", "hours.view")
    _user("nora", made["key"], active=False)
    assert _code(admin.delete(f"/api/roles/{made['key']}")) == (409, "role.in_use")
    with pytest.raises(IntegrityError):
        _sql("DELETE FROM roles WHERE name = 'Desk'")


def test_a_change_counts_from_the_next_request_on(admin, other):
    made = _role(admin, "Desk", "hours.view")
    nora = _as(other, "nora", made["key"])
    me = nora.get("/api/auth/me").json()
    assert (me["role"], me["role_name"]) == (made["key"], "Desk")
    assert me["permissions"] == ["hours.view"]
    assert nora.get("/api/schedules").status_code == 200
    assert nora.get("/api/extensions").status_code == 403
    assert _put(admin, made["key"], "Desk", "extensions.view").status_code == 200
    assert nora.get("/api/schedules").status_code == 403
    assert nora.get("/api/extensions").status_code == 200


def test_nobody_gives_or_changes_more_than_they_have(admin, other):
    manager = _role(admin, "Manager", "users.manage", "hours.manage")
    strong = _role(admin, "Strong", "trunks.manage")
    weak = _role(admin, "Weak", "hours.view")
    mona = _as(other, "mona", manager["key"])

    assert _role(mona, "New", "trunks.view", status=403) == "role.more_than_own"
    assert _role(mona, "New", "hours.manage")["permissions"] == ["hours.manage", "hours.view"]
    more = _put(mona, weak["key"], "Weak", "hours.view", "trunks.view")
    assert _code(more) == (403, "role.more_than_own")
    # A stronger role cannot be made weaker either, or taken away.
    assert _code(_put(mona, strong["key"], "S", "hours.view")) == (403, "role.more_than_own")
    assert _code(mona.delete(f"/api/roles/{strong['key']}")) == (403, "role.more_than_own")
    assert _code(_put(mona, manager["key"], "M", "hours.view")) == (409, "role.own")
    assert _code(mona.delete(f"/api/roles/{manager['key']}")) == (409, "role.own")
    body = mona.get("/api/roles").json()
    assert set(body["grantable"]) == {"users.manage", "hours.manage", "hours.view"}
    may = {r["name"]: r["may_change"] for r in body["roles"]}
    assert may == {
        "admin": False, "operator": False, "Manager": False, "New": True, "Strong": False,
        "Weak": True,
    }  # fmt: skip


def _extension(client, **more):
    return client.post("/api/extensions", json={"number": "1001", "display_name": "One"} | more)


def test_secrets_do_not_come_with_change(admin, other):
    changer = _role(admin, "Changer", "extensions.manage", "voicemail.manage", "phones.manage")
    nora = _as(other, "nora", changer["key"])
    assert _extension(nora, voicemail=True).status_code == 201
    for url in (
        "/api/extensions/1001/secret",
        "/api/extensions/1001/voicemail-pin",
        "/api/extensions/export?include_secrets=true",
        "/api/phones/001122334455/config",
        "/api/phones/001122334455/provisioning",
        "/api/voicemail/1001/messages/1-00000000/audio",
    ):
        assert _code(nora.get(url)) == (403, "auth.forbidden"), url
    # A new link or an open TFTP file gives the SIP password just like the old link.
    for url in ("provisioning", "tftp"):
        assert nora.post(f"/api/phones/001122334455/{url}").status_code == 403
    assert nora.get("/api/extensions/export").status_code == 200

    _put(admin, changer["key"], "Changer", "extensions.secrets")
    assert nora.get("/api/extensions/1001/secret").status_code == 200
    assert nora.get("/api/extensions/export?include_secrets=true").status_code == 200
    assert nora.patch("/api/extensions/1001", json={"enabled": False}).status_code == 403


def test_a_new_password_is_as_good_as_the_old_one(admin, other):
    """Setting one tells it too: who may change an extension cannot take it over."""
    assert admin.post("/api/extensions", json={"number": "1001", "display_name": "A"}).is_success
    boss = _as(other, "nora", _role(admin, "Desk", "extensions.manage")["key"])
    url = "/api/extensions/1001"
    # A mailbox that was never on has no PIN to protect.
    pin = {"voicemail": True, "voicemail_pin": "4827"}
    assert boss.patch(url, json={"display_name": "B", **pin}).status_code == 200
    for body in ({"password": "Abcdefgh12345678xyz"}, {"voicemail_pin": "5938"}):
        assert _code(boss.patch(url, json=body)) == (403, "auth.forbidden"), body
        assert admin.patch(url, json=body).status_code == 200, body
    for what in ("regenerate-secret", "regenerate-voicemail-pin"):
        assert _code(boss.post(f"{url}/{what}")) == (403, "auth.forbidden")
    _user("sam", _role(admin, "Keys", "extensions.secrets")["key"])
    assert login(other, "sam").status_code == 200
    assert other.post(f"{url}/regenerate-secret").status_code == 200
    assert other.patch(url, json={"display_name": "C"}).status_code == 403


def test_a_saved_trunk_password_goes_to_no_other_server(admin, other):
    _sql("DELETE FROM trunks")
    trunk = {
        "name": "line",
        "label": "Line",
        "type": "registration",
        "host": "sip.example.com",
        "username": "u1",
        "password": "Secret-pass-1",
    }
    try:
        assert admin.post("/api/trunks", json=trunk).status_code == 201
        boss = _as(other, "nora", _role(admin, "Lines", "trunks.manage")["key"])
        assert boss.patch("/api/trunks/line", json={"label": "New"}).status_code == 200
        same = {"host": "sip.example.com", "label": "Same"}
        assert boss.patch("/api/trunks/line", json=same).status_code == 200
        for body in ({"host": "sip.example.net"}, {"port": 5099}):
            assert _code(boss.patch("/api/trunks/line", json=body)) == (403, "auth.forbidden")
        assert admin.get("/api/trunks/line").json()["host"] == "sip.example.com"
        typed = {"host": "sip.example.net", "password": "Secret-pass-2"}
        assert boss.patch("/api/trunks/line", json=typed).status_code == 200
        assert admin.patch("/api/trunks/line", json={"port": 5099}).status_code == 200
    finally:
        _sql("DELETE FROM trunks")


def test_keeping_calls_shorter_cannot_delete_recordings(admin, other):
    boss = _as(other, "nora", _role(admin, "Setup", "system.settings", "reports.view")["key"])
    url = "/api/settings/call-records"
    old = admin.get(url).json()["retention_days"]
    keep = admin.get("/api/recordings/settings").json()
    try:
        days = {k: keep[k] for k in ("all", "max_gb")} | {"keep_days": 90}
        assert admin.put("/api/recordings/settings", json=days).status_code == 200
        assert boss.put(url, json={"retention_days": 100}).status_code == 200
        assert _code(boss.put(url, json={"retention_days": 60})) == (403, "auth.forbidden")
        assert boss.get(url).json() == {"retention_days": 100}
        assert admin.put(url, json={"retention_days": 60}).status_code == 200
        assert boss.put(url, json={"retention_days": 80}).status_code == 200  # longer is fine
    finally:
        admin.put(url, json={"retention_days": old})
        back = {k: keep[k] for k in ("all", "max_gb", "keep_days")}
        assert admin.put("/api/recordings/settings", json=back).status_code == 200


def test_recording_rules_are_for_admins(admin, other):
    changer = _role(admin, "Changer", "extensions.manage", "queues.manage")
    nora = _as(other, "nora", changer["key"])
    assert _extension(nora, recording="always").status_code == 403
    assert _extension(nora, recording="default").status_code == 201
    url = "/api/extensions/1001"
    assert nora.patch(url, json={"recording": "never"}).status_code == 403
    assert admin.patch(url, json={"recording": "never"}).status_code == 200
    # The form sends the rule too; unchanged it is no obstacle.
    same = nora.patch(url, json={"recording": "never", "display_name": "Two"})
    assert same.status_code == 200 and same.json()["display_name"] == "Two"
    queue = {"number": "2299", "name": "Q", "members": ["1001"]}
    assert nora.post("/api/queues", json=queue | {"recording": "always"}).status_code == 403
    assert nora.post("/api/queues", json=queue | {"recording": "default"}).status_code == 201
    change = nora.put("/api/queues/2299", json=queue | {"recording": "ask"})
    assert change.status_code == 403
    assert nora.delete("/api/queues/2299").status_code == 204


def test_the_web_password_of_a_phone_is_a_secret(admin, other):
    role = _role(admin, "Phones", "phones.manage", "system.settings")
    nora = _as(other, "nora", role["key"])
    phone = {"vendor": "grandstream", "model": "GXP1625"}
    url, default = "/api/phones/00:0B:82:00:00:01", "/api/settings/phones"
    made = admin.post(
        "/api/phones", json=phone | {"mac": "00:0B:82:00:00:01", "web_password": "First-pass-1"}
    )
    assert made.status_code == 201, made.text
    try:
        assert nora.put(url, json=phone | {"label": "Hall"}).status_code == 200
        for password in ("Other-pass-2", ""):
            assert nora.put(url, json=phone | {"web_password": password}).status_code == 403
        assert nora.get(f"{url}/web-password").status_code == 403
        kept = admin.get(f"{url}/web-password").json()["password"]
        assert kept == "First-pass-1"
        assert nora.put(default, json={"password": "Other-pass-2"}).status_code == 403
        assert admin.put(default, json={"password": "Other-pass-2"}).status_code == 200
        assert nora.put(default, json={"password": None}).status_code == 200
    finally:
        assert admin.delete(url).status_code == 204


def test_backups_without_their_pass_phrase(admin, other):
    role = _role(admin, "Backups", "system.backups")
    nora = _as(other, "nora", role["key"])
    plan = {"enabled": False, "time": "03:00"}
    url = "/api/backups/settings"
    assert nora.put(url, json=plan).status_code == 200
    assert nora.put(url, json=plan | {"recordings": False}).status_code == 200
    assert nora.put(url, json=plan | {"recordings": True}).status_code == 403
    assert nora.put(url, json=plan | {"passphrase": "a long pass phrase 1"}).status_code == 403
    name = "raushpbx-20270101-030000.tar.gz.age"
    assert nora.post(f"/api/backups/{name}/restore", json={"passphrase": "x"}).status_code == 403


def test_names_without_settings(admin, other):
    assert _extension(admin, voicemail=True).status_code == 201
    role = _role(admin, "Hours", "hours.view")
    names = _as(other, "nora", role["key"]).get("/api/names").json()
    assert names["extensions"] == [
        {"number": "1001", "display_name": "One", "enabled": True, "voicemail": True}
    ]
    assert set(names) == {
        "extensions", "menus", "groups", "queues", "trunks", "schedules", "sounds"
    }  # fmt: skip


def _cli(settings, *args):
    return asyncio.run(run(build_parser().parse_args(args), settings))


def test_the_command_line_knows_own_roles(admin, settings):
    made = _role(admin, "Front desk", "hours.view")
    assert "created Front desk" in _cli(settings, "create-user", "ali", "--role", "front desk")
    assert "Front desk" in _cli(settings, "list-users")
    with pytest.raises(Exception, match="admin, operator, Front desk"):
        _cli(settings, "set-role", "ali", "--role", "boss")
    assert "now operator" in _cli(settings, "set-role", "ali", "--role", "operator")
    assert "now Front desk" in _cli(settings, "set-role", "ali", "--role", made["key"])


def test_the_last_admin_stays(settings):
    _user("sleeping", Role.admin, active=False)
    for change in (["disable", "admin"], ["set-role", "admin", "--role", "operator"]):
        with pytest.raises(AppError) as exc:
            _cli(settings, *change)
        assert exc.value.code == "user.last_admin"
    _cli(settings, "set-role", "admin", "--role", "admin")  # no change
    _cli(settings, "enable", "sleeping")
    _cli(settings, "disable", "admin")
    _cli(settings, "disable", "admin")  # is off already


def test_two_admins_cannot_remove_each_other_at_once():
    _user("second", Role.admin)

    async def both():
        engine = make_engine(TEST_DATABASE_URL)
        sessions = make_sessionmaker(engine)
        arrived = asyncio.Event()

        async def first():
            async with sessions() as db:
                user = await db.scalar(select(User).where(User.username == "admin"))
                await roles.keep_an_admin(db, user)
                arrived.set()
                await asyncio.sleep(0.3)
                user.is_active = False
                await db.commit()

        async def second():
            await arrived.wait()
            async with sessions() as db:
                user = await db.scalar(select(User).where(User.username == "second"))
                with pytest.raises(AppError, match="last active admin"):
                    await roles.keep_an_admin(db, user)

        try:
            await asyncio.gather(first(), second())
        finally:
            await engine.dispose()

    asyncio.run(both())


def test_existing_users_keep_their_role_over_the_update(admin):
    _user("oper", Role.operator)
    made = _role(admin, "Desk", "hours.view")
    _user("nora", made["key"])
    downgrade(TEST_DATABASE_URL, "0033")
    try:
        before = _sql("SELECT username, role FROM users ORDER BY username")[0].all()
        # The version before knows no other role; nobody gets more than they had.
        assert before == [("admin", "admin"), ("nora", "operator"), ("oper", "operator")]
    finally:
        upgrade(TEST_DATABASE_URL)
    me = admin.get("/api/auth/me").json()
    assert me["role"] == "admin" and set(me["permissions"]) == ROLES["admin"]

    async def rows(db):
        await db.execute(update(PanelRole).values(name=PanelRole.name))
        return {r.key: r.permissions for r in await db.scalars(select(PanelRole))}

    assert _db(rows) == {"admin": [], "operator": []}


def test_a_group_opens_an_extension_only_with_the_right_for_extensions(admin, other):
    """The members of a group may call an extension whose rule names it (rpbx.callers)."""
    for n in ("1001", "1002", "1003"):
        admin.post("/api/extensions", json={"number": n, "display_name": n})
    group = {"name": "Board", "members": ["1002"], "fallback": {"type": "hangup"}}
    assert admin.post("/api/ring-groups", json=group | {"number": "2100"}).status_code == 201
    rule = {"groups": ["2100"], "other": {"type": "announcement"}}
    assert admin.patch("/api/extensions/1001", json={"callers": rule}).status_code == 200
    key = _role(admin, "Groups", "groups.manage")["key"]
    _as(other, "gina", key)

    def save(client, *members):
        return client.put("/api/ring-groups/2100", json=group | {"members": list(members)})

    assert save(other, "1002").status_code == 200
    assert _code(save(other, "1002", "1003")) == (403, "auth.forbidden")
    assert admin.get("/api/ring-groups/2100").json()["members"] == ["1002"]
    assert save(admin, "1002", "1003").status_code == 200
    assert _audit("group.update")[-1].details["opened"] == ["extension 1001 (who may call)"]
    assert save(other, "1003").status_code == 200  # fewer may call
    assert admin.patch("/api/extensions/1001", json={"callers": None}).status_code == 200
    assert save(other, "1003", "1002").status_code == 200

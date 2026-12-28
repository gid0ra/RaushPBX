"""Phone and management networks against real PostgreSQL + Redis."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx import firewall, networks
from rpbx.cli import build_parser, run
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AppSetting, AuditLog
from rpbx.provisioning import create_prov_app

from .conftest import TEST_DATABASE_URL
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

URL = "/api/settings/networks"
LAN = "192.0.2.0/24"
OTHER = "198.51.100.0/24"


@pytest.fixture
def lan(settings):
    settings.lan_cidr = LAN
    return settings


@pytest.fixture
def app(lan):
    return create_app(lan)


@pytest.fixture
def client(app):
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        yield c


class PanelFrom:
    """The same panel session, opened from this address (as nginx reports it)."""

    def __init__(self, client, address):
        self.client, self.headers = client, {"X-Real-IP": address}

    def get(self, url):
        return self.client.get(url, headers=self.headers)

    def put(self, url, json):
        return self.client.put(url, headers=self.headers, json=json)

    def post(self, url, json=None):
        return self.client.post(url, headers=self.headers, json=json)


def _put(client, phone, management):
    return client.put(URL, json={"phone": phone, "management": management})


def _code(resp):
    return resp.json()["error"]["code"]


def _actions():
    return asyncio.run(_query(select(AuditLog.action).where(AuditLog.target == "network")))


def test_upgrade_fills_both_from_the_env(client):
    state = login(client, "admin").get(URL).json()
    assert state["phone"] == [LAN] and state["management"] == [LAN]
    assert state["pending"] is None and state["your_address"] is None


def test_phone_networks_apply_at_once(client, lan):
    admin = login(client, "admin")
    state = _put(admin, [LAN, OTHER], [LAN]).json()
    assert state["phone"] == [LAN, OTHER] and state["pending"] is None
    for address, status in (("192.0.2.9", 404), ("198.51.100.9", 404), ("203.0.113.9", 403)):
        with TestClient(create_prov_app(lan), client=(address, 5000)) as phone:
            assert phone.get("/p/x/y.cfg").status_code == status, address
    admin.post("/api/auth/logout")
    oper = login(client, "oper")
    assert oper.get(URL).status_code == 200
    assert _put(oper, [LAN], [LAN]).status_code == 403
    assert oper.post(URL + "/confirm", json={"id": "x"}).status_code == 403
    assert oper.post(URL + "/revert").status_code == 403


def test_bad_lists_are_refused(client):
    admin = login(client, "admin")
    assert _code(_put(admin, [LAN], [])) == "network.empty"
    assert _code(_put(admin, [LAN], ["fd00::/64"])) == "network.ipv6_not_supported"
    assert _code(_put(admin, [LAN, "192.0.2.128/25"], [LAN])) == "network.overlap"
    assert _code(_put(admin, ["x"], [LAN])) == "network.invalid_subnet"
    assert admin.get(URL).json()["management"] == [LAN]


def test_cannot_leave_out_own_address(client):
    login(client, "admin")
    lan_admin = PanelFrom(client, "192.0.2.20")
    assert lan_admin.get(URL).json()["your_address"] == "192.0.2.20"
    resp = _put(lan_admin, [LAN], [OTHER])
    assert resp.status_code == 409 and _code(resp) == "network.would_lock_out"
    assert lan_admin.get(URL).json()["pending"] is None


def test_management_change_needs_confirmation(client):
    admin = login(client, "admin")
    inside, outside = PanelFrom(client, "192.0.2.20"), PanelFrom(client, "198.51.100.20")
    assert _code(outside.get(URL)) == "network.address_not_allowed"
    assert outside.get("/api/health").status_code == 200

    pending = _put(admin, [LAN], [OTHER]).json()["pending"]
    assert pending["management"] == [OTHER] and 55 <= pending["seconds_left"] <= 60
    # Tried at once: the new network is in, the old one out, the tunnel always in.
    assert outside.get(URL).status_code == 200
    assert inside.get(URL).status_code == 403
    assert admin.get(URL).json()["management"] == [LAN]  # still the confirmed one

    assert _code(admin.post(URL + "/confirm", json={"id": "old"})) == "network.confirm_expired"
    state = outside.post(URL + "/confirm", json={"id": pending["id"]}).json()
    assert state["management"] == [OTHER] and state["pending"] is None
    assert inside.get(URL).status_code == 403 and outside.get(URL).status_code == 200
    assert _actions() == ["settings.update", "settings.management_networks_confirmed"]


def test_unconfirmed_change_goes_back(client, lan, monkeypatch):
    admin = login(client, "admin")
    inside, outside = PanelFrom(client, "192.0.2.20"), PanelFrom(client, "198.51.100.20")
    monkeypatch.setattr(networks, "CONFIRM_SECONDS", 1)
    pending = _put(admin, [LAN], [OTHER]).json()["pending"]
    assert outside.get(URL).status_code == 200
    asyncio.run(asyncio.sleep(1.1))
    # Back without anything having to run: the time alone decides.
    assert inside.get(URL).json()["pending"] is None
    assert outside.get(URL).status_code == 403
    late = admin.post(URL + "/confirm", json={"id": pending["id"]})
    assert late.status_code == 409 and _code(late) == "network.confirm_expired"

    async def expire():
        engine = make_engine(lan.database_url)
        try:
            async with make_sessionmaker(engine)() as db:
                return await networks.drop_expired(db)
        finally:
            await engine.dispose()

    assert asyncio.run(expire()) is True
    assert asyncio.run(expire()) is False
    assert _actions() == ["settings.update", "settings.management_networks_reverted"]


def test_go_back_now(client):
    admin = login(client, "admin")
    _put(admin, [LAN], [OTHER])
    state = admin.post(URL + "/revert").json()
    assert state["pending"] is None and state["management"] == [LAN]
    # Saving the confirmed list again also ends a change being tried.
    _put(admin, [LAN], [OTHER])
    assert _put(admin, [LAN], [LAN]).json()["pending"] is None


def test_firewall_sees_trial_and_confirmation(client, lan):
    admin = login(client, "admin")

    async def lists():
        engine = make_engine(TEST_DATABASE_URL)
        async with make_sessionmaker(engine)() as db:
            result = await firewall._lists(db, lan)
        await engine.dispose()
        return result

    before = asyncio.run(lists())
    pending = _put(admin, [LAN], [OTHER]).json()["pending"]
    tried = asyncio.run(lists())
    assert admin.post(URL + "/confirm", json={"id": pending["id"]}).status_code == 200
    assert len({repr(x) for x in (before, tried, asyncio.run(lists()))}) == 3


def test_console_command(client, lan):
    admin = login(client, "admin")
    _put(admin, [LAN], [OTHER])

    def cli(*args):
        return asyncio.run(run(build_parser().parse_args(args), lan))

    assert cli("list-networks", "management") == OTHER
    assert cli("list-networks", "management", "--confirmed") == LAN
    assert cli("list-networks", "phone") == LAN
    # From the console the change counts at once and ends the one being tried.
    cli("set-networks", "management", "203.0.113.0/24", LAN)
    state = admin.get(URL).json()
    assert state["management"] == ["203.0.113.0/24", LAN] and state["pending"] is None
    with pytest.raises(Exception, match="IPv4"):
        cli("set-networks", "management", "fd00::/64")
    stored = asyncio.run(
        _query(select(AppSetting.value).where(AppSetting.key == networks.MANAGEMENT_KEY))
    )
    assert stored == [["203.0.113.0/24", LAN]]

"""A phone gets another extension: old settings shown until it fetches, "send settings" to this
phone only, and the end of the old registration. Real PostgreSQL + Redis, Asterisk faked."""

import asyncio

import pytest
import redis.asyncio as aioredis
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from rpbx import phone_refresh, tftp
from rpbx.asterisk.ami import AmiError
from rpbx.asterisk.apply import WANTED_KEY
from rpbx.crypto import SecretBox
from rpbx.db import make_engine, make_sessionmaker
from rpbx.main import create_app
from rpbx.models import AuditLog, Phone
from rpbx.provisioning import TftpFiles, close_registered_windows, create_prov_app

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

CISCO, GRAND = "001ebe123456", "c074ad000001"
CISCO_UA, GRAND_UA = "Cisco-CP7940G/8.0", "Grandstream GXP1625 1.0.7.81"
IP = "192.0.2.50"


def _contact(number, ip, agent, expires="2000", call="c1"):
    return {
        "Event": "ContactList",
        "ObjectName": f"{number};@{ip}",
        "Uri": f"sip:{number}@{ip}:5060",
        "UserAgent": agent,
        "ExpirationTime": expires,
        "CallId": call,
    }


class FakeAsterisk:
    def __init__(self, *contacts):
        self.contacts = list(contacts)
        self.calls: list[str] = []
        self.notified: list[str] = []
        self.fails = False

    async def pjsip_contacts(self):
        if self.fails:
            raise AmiError("down")
        return list(self.contacts)

    async def channels(self):
        return [{"Channel": f"PJSIP/{n}-00000001"} for n in self.calls]

    async def notify(self, uri, event):
        assert event == "check-sync"
        self.notified.append(uri)

    async def expire_contact(self, name, endpoint):
        before = len(self.contacts)
        self.contacts = [c for c in self.contacts if c["ObjectName"] != name]
        return len(self.contacts) < before

    def numbers(self):
        return sorted((c["ObjectName"].split(";")[0], c["Uri"]) for c in self.contacts)


@pytest.fixture
def lan(settings, tmp_path):
    settings.lan_cidr = "192.0.2.0/24"
    settings.pbx_address = "192.0.2.10"
    settings.tftp_dir = str(tmp_path)
    import redis

    r = redis.Redis.from_url(settings.redis_url)

    def flush():
        for pattern in ("rpbx:tftp:*", "rpbx:prov:*", "rpbx:phone:*"):
            for key in r.scan_iter(pattern):
                r.delete(key)

    flush()
    yield settings
    flush()


async def _with(settings, work):
    engine = make_engine(settings.database_url)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    try:
        return await work(redis, make_sessionmaker(engine))
    finally:
        await redis.aclose()
        await engine.dispose()


def _tftp(settings, name, ip=IP):
    async def work(redis, sessions):
        files = TftpFiles(settings, sessions, redis, SecretBox(settings.secret_key))
        try:
            return await files(tftp.plain_name(name), ip)
        except tftp.Refused:
            return None

    return asyncio.run(_with(settings, work))


def _watch(settings, ami):
    return asyncio.run(_with(settings, lambda r, s: phone_refresh.end_old_registrations(r, ami, s)))


def _sql(statement, **values):
    async def work(_redis, sessions):
        async with sessions() as db:
            await db.execute(text(statement), values)
            await db.commit()

    return work


def _setup(admin, mac, vendor, model):
    for n in ("1030", "1031"):
        admin.post("/api/extensions", json={"number": n, "display_name": f"Desk {n}"})
    body = {"vendor": vendor, "model": model, "extension": "1030"}
    resp = admin.post("/api/phones", json={"mac": mac, **body})
    assert resp.status_code == 201, resp.text
    assert resp.json()["settings_state"] == "never" and resp.json()["old_extensions"] == []
    return body


def _state(admin, mac):
    return next(p for p in admin.get("/api/phones").json() if p["mac"] == mac)["settings_state"]


def _fetch(settings, link, mac, ip=IP):
    with TestClient(create_prov_app(settings), client=(ip, 5000)) as phone:
        path = link["file_url"].split("8485", 1)[1]
        ua = {"User-Agent": f"Grandstream Model HW GXP1625 DevId {mac}"}
        resp = phone.get(path, headers=ua)
        assert resp.status_code == 200, resp.text
        return resp.text


def test_grandstream_by_switching_off_and_on(lan):
    with TestClient(create_app(lan)) as api:
        admin = login(api, "admin")
        body = _setup(admin, GRAND, "grandstream", "GXP1625")
        link = admin.get(f"/api/phones/{GRAND}/provisioning").json()
        assert "<P35>1030</P35>" in _fetch(lan, link, GRAND)
        assert _state(admin, GRAND) == "current"
        # A label or model is not in the file's account: nothing to fetch.
        admin.put(f"/api/phones/{GRAND}", json={**body, "label": "Desk"})
        assert _state(admin, GRAND) == "current"

        # Another extension: old until fetched; changed back: not old any more.
        out = admin.put(f"/api/phones/{GRAND}", json={**body, "extension": "1031"}).json()
        assert out["settings_state"] == "old" and out["old_extensions"] == ["1030"]
        assert admin.put(f"/api/phones/{GRAND}", json=body).json()["settings_state"] == "current"
        # A new SIP password shows too, and so do another name and voicemail.
        admin.post("/api/extensions/1030/regenerate-secret")
        assert _state(admin, GRAND) == "old"
        _fetch(lan, link, GRAND)
        assert _state(admin, GRAND) == "current"

        # The link stays the same; the old registration ends after the fetch, never before, and
        # only this phone's.
        other = _contact("1030", "192.0.2.60", "Linphone/5.2")
        ami = FakeAsterisk(_contact("1030", IP, GRAND_UA), other)
        api.app.state.ami = ami
        admin.put(f"/api/phones/{GRAND}", json={**body, "extension": "1031"})
        update = admin.get(f"/api/phones/{GRAND}/update").json()
        assert update["settings_state"] == "old" and update["registered"] == ["1030"]
        assert update["send"] == "unsupported"  # the maker does not describe it
        resp = admin.post(f"/api/phones/{GRAND}/update")
        assert resp.status_code == 409 and ami.notified == []
        assert resp.json()["error"]["code"] == "phone.send_unsupported"
        assert _watch(lan, ami) == [] and len(ami.contacts) == 2
        assert admin.get(f"/api/phones/{GRAND}/provisioning").json()["url"] == link["url"]
        file = _fetch(lan, link, GRAND)
        assert "<P35>1031</P35>" in file and "1030" not in file
        assert _watch(lan, ami) == ["1030"] and ami.contacts == [other]
        update = admin.get(f"/api/phones/{GRAND}/update").json()
        assert update["settings_state"] == "current" and update["registered"] == []
        assert update["old_extensions"] == []

        # It registered with the old one again before it restarted: ended with the new one.
        ami.contacts.append(_contact("1030", IP, GRAND_UA, call="c2"))
        assert _watch(lan, ami) == []
        ami.contacts.append(_contact("1031", IP, GRAND_UA))
        assert _watch(lan, ami) == ["1030"]
        assert ami.numbers() == [
            ("1030", "sip:1030@192.0.2.60:5060"),
            ("1031", "sip:1031@192.0.2.50:5060"),
        ]
        assert _watch(lan, ami) == []  # done

        # The old extension is free for another phone.
        new = {"mac": "c074ad000002", "vendor": "grandstream", "extension": "1030"}
        assert admin.post("/api/phones", json=new).status_code == 201
    actions = asyncio.run(_query(select(AuditLog.action).where(AuditLog.action.like("phone.%"))))
    assert actions.count("phone.old_extension_ended") == 2
    assert "phone.send_settings" not in actions


def test_another_address_after_the_restart(lan):
    """The registration at the address before stays until the phone is seen with its new
    extension; one that another device made there meanwhile stays for good."""
    with TestClient(create_app(lan)) as api:
        admin = login(api, "admin")
        body = _setup(admin, GRAND, "grandstream", "GXP1625")
        link = admin.get(f"/api/phones/{GRAND}/provisioning").json()
        _fetch(lan, link, GRAND)
        admin.put(f"/api/phones/{GRAND}", json={**body, "extension": "1031"})
        _fetch(lan, link, GRAND, ip="192.0.2.70")
        for replaced, left in ((False, 1), (True, 2)):
            ami = FakeAsterisk(_contact("1030", IP, GRAND_UA))
            if replaced:  # the same once more
                admin.put(f"/api/phones/{GRAND}", json=body)
                _fetch(lan, link, GRAND)
                admin.put(f"/api/phones/{GRAND}", json={**body, "extension": "1031"})
                _fetch(lan, link, GRAND, ip="192.0.2.70")
            assert _watch(lan, ami) == []
            if replaced:
                ami.contacts = [_contact("1030", IP, GRAND_UA, call="another device")]
            ami.contacts.append(_contact("1031", "192.0.2.70", GRAND_UA))
            _watch(lan, ami)
            assert len(ami.contacts) == left
        # Restarted and registered before the first look: ended at once.
        admin.put(f"/api/phones/{GRAND}", json=body)
        _fetch(lan, link, GRAND)
        admin.put(f"/api/phones/{GRAND}", json={**body, "extension": "1031"})
        _fetch(lan, link, GRAND, ip="192.0.2.70")
        new = _contact("1031", "192.0.2.70", GRAND_UA)
        ami = FakeAsterisk(_contact("1030", IP, GRAND_UA), new)
        assert _watch(lan, ami) == ["1030"] and ami.contacts == [new]


def test_cisco_7940_is_told_to_fetch(lan, monkeypatch):
    own = "SIP001EBE123456.cnf"
    with TestClient(create_app(lan)) as api:
        admin = login(api, "admin")
        body = _setup(admin, CISCO, "cisco-79xx", "7940")
        admin.post(f"/api/phones/{CISCO}/tftp")
        assert b'line1_name: "1030"' in _tftp(lan, own)
        admin.delete(f"/api/phones/{CISCO}/tftp")
        assert _state(admin, CISCO) == "current"
        out = admin.put(f"/api/phones/{CISCO}", json={**body, "extension": "1031"}).json()
        assert out["settings_state"] == "old" and out["old_extensions"] == ["1030"]

        def refused(ami, code, status=409):
            api.app.state.ami = ami
            assert admin.get(f"/api/phones/{CISCO}/update").json()["send"] == code
            resp = admin.post(f"/api/phones/{CISCO}/update")
            assert resp.status_code == status
            assert resp.json()["error"]["code"] == f"phone.send_{code}"
            assert not admin.get(f"/api/phones/{CISCO}/tftp").json()["open"]
            assert ami is None or ami.notified == []

        phone, other = (
            _contact("1030", IP, CISCO_UA),
            _contact("1030", "192.0.2.60", CISCO_UA),
        )
        refused(None, "no_asterisk", 503)
        down = FakeAsterisk(phone)
        down.fails = True
        refused(down, "no_asterisk", 503)
        refused(FakeAsterisk(other), "not_registered")
        # Calls itself this phone, but the last fetch was from another address: the file that
        # would be opened holds the new password.
        named = _contact("1030", "192.0.2.61", "Cisco-CP7940G/8.0 001EBE123456")
        refused(FakeAsterisk(named), "other_address")
        busy = FakeAsterisk(phone, other)
        busy.calls = ["1030"]
        refused(busy, "in_call")
        assert _tftp(lan, "syncinfo.xml") is None  # nothing was asked

        # To this phone at its old extension; its file opens first.
        ami = FakeAsterisk(other, phone)
        api.app.state.ami = ami
        out = admin.post(f"/api/phones/{CISCO}/update").json()
        assert ami.notified == [f"sip:1030@{IP}:5060"]
        assert out["result"] == "waiting" and out["settings_state"] == "old"
        assert admin.get(f"/api/phones/{CISCO}/tftp").json()["open"]
        # And for this phone alone, also when another address asks first.
        assert _tftp(lan, own, "192.0.2.61") is None
        # Only this phone gets a new sync value, so only it restarts; a new one each time.
        first = _tftp(lan, "syncinfo.xml")
        assert (
            first.startswith(b'<IMAGE VERSION="*" SYNC="')
            and _tftp(lan, "syncinfo.xml", "192.0.2.60") is None
        )
        assert _tftp(lan, "SyncInfo.xml") == first
        admin.post(f"/api/phones/{CISCO}/update")
        assert _tftp(lan, "syncinfo.xml") != first
        # Too late without a fetch; a fetch after that still counts.
        monkeypatch.setattr(phone_refresh, "FETCH_SECONDS", -1)
        update = admin.get(f"/api/phones/{CISCO}/update").json()
        assert update["result"] == "not_fetched" and update["settings_state"] == "old"
        assert b'line1_name: "1031"' in _tftp(lan, own)
        update = admin.get(f"/api/phones/{CISCO}/update").json()
        assert update["result"] == "fetched" and update["settings_state"] == "current"
        assert _tftp(lan, "syncinfo.xml") is None
        # Fetched is not registered.
        assert update["registered"] == []
        assert _watch(lan, ami) == ["1030"] and ami.contacts == [other]
        # Asterisk's configuration depends on it, so the API is asked to write it again.
        assert asyncio.run(_with(lan, lambda r, _s: r.getdel(WANTED_KEY))) == "1"
        ami.contacts.append(_contact("1031", IP, CISCO_UA))
        assert admin.get(f"/api/phones/{CISCO}/update").json()["registered"] == ["1031"]

        # Without an extension there is no file to send.
        admin.put(f"/api/phones/{CISCO}", json={**body, "extension": None})
        assert _state(admin, CISCO) == "old"
        resp = admin.post(f"/api/phones/{CISCO}/update")
        assert resp.json()["error"]["code"] == "phone.no_extension"

        api.post("/api/auth/logout")
        oper = login(api, "oper")
        assert oper.get(f"/api/phones/{CISCO}/update").status_code == 200
        assert oper.post(f"/api/phones/{CISCO}/update").status_code == 403
    rows = asyncio.run(
        _query(select(AuditLog.details).where(AuditLog.action == "phone.send_settings"))
    )
    assert rows == [{"extension": "1031", "to": IP}] * 2


def test_phones_of_an_earlier_version_get_no_false_warning(lan):
    with TestClient(create_app(lan)) as api:
        admin = login(api, "admin")
        body = _setup(admin, GRAND, "grandstream", "GXP1625")
        _fetch(lan, admin.get(f"/api/phones/{GRAND}/provisioning").json(), GRAND)
    for mark in (None, "otherkey:" + "0" * 64):  # before 0030; restored with another key
        asyncio.run(
            _with(
                lan,
                _sql(
                    "update phones set prov_fetched_mark = :mark, prov_fetched_extensions = null",
                    mark=mark,
                ),
            )
        )
        with TestClient(create_app(lan)) as api:
            admin = login(api, "admin")
            for _ in range(50):
                state = _state(admin, GRAND)
                if state != "unknown":
                    break
                asyncio.run(asyncio.sleep(0.05))
            assert state == "current"
            out = admin.put(f"/api/phones/{GRAND}", json={**body, "extension": "1031"}).json()
            assert out["settings_state"] == "old" and out["old_extensions"] == ["1030"]
            admin.put(f"/api/phones/{GRAND}", json=body)
    marks = asyncio.run(_query(select(Phone.prov_fetched_mark)))
    numbers = asyncio.run(_query(select(Phone.prov_fetched_extensions)))
    assert marks[0] and numbers == [["1030"]]


def test_second_extension_comes_and_goes(lan):
    own, second = "SIP001EBE123456.cnf", _contact("1031", IP, CISCO_UA, "3000", "c2")
    with TestClient(create_app(lan)) as api:
        admin = login(api, "admin")
        body = _setup(admin, CISCO, "cisco-79xx", "7940")
        url = f"/api/phones/{CISCO}"
        api.app.state.ami = ami = FakeAsterisk(_contact("1030", IP, CISCO_UA, "1000"))

        def close():
            return asyncio.run(_with(lan, lambda r, s: close_registered_windows(r, ami, s)))

        out = admin.put(url, json={**body, "accounts": ["1030", "1031"]}).json()
        assert out["settings_state"] == "never"
        assert admin.post(f"{url}/tftp").json()["missing"] == ["1030", "1031"]
        text = _tftp(lan, own)
        assert b'line1_name: "1030"' in text and b'line2_name: "1031"' in text
        assert _state(admin, CISCO) == "current"
        # Open until both have registered.
        ami.contacts = [_contact("1030", IP, CISCO_UA, "2000")]
        assert close() == [] and admin.get(f"{url}/tftp").json()["missing"] == ["1031"]
        ami.contacts.append(second)
        assert close() == [CISCO] and not admin.get(f"{url}/tftp").json()["open"]
        # A disabled extension is not waited for.
        admin.post(f"{url}/tftp")
        assert admin.patch("/api/extensions/1031", json={"enabled": False}).status_code == 200
        ami.contacts = [_contact("1030", IP, CISCO_UA, "4000"), second]
        assert close() == [CISCO]
        admin.patch("/api/extensions/1031", json={"enabled": True})

        # A change of the second one counts as old settings too, and so does its removal.
        admin.put(url, json={**body, "accounts": ["1030"]})
        assert _state(admin, CISCO) == "old"
        update = admin.get(f"{url}/update").json()
        assert update["old_extensions"] == ["1031"]
        assert update["registered"] == ["1030", "1031"]
        admin.post(f"{url}/update")
        assert b'line2_name: "UNPROVISIONED"' in _tftp(lan, own)
        assert _state(admin, CISCO) == "current"
        assert _watch(lan, ami) == ["1031"]
        assert [c["ObjectName"] for c in ami.contacts] == [f"1030;@{IP}"]
        # Until it restarts, 1030 renews its registration, and 1031 may come back with it. Only a
        # registration of 1030 with another Call-ID says that the phone has restarted.
        ami.contacts = [_contact("1030", IP, CISCO_UA, "5000"), _contact("1031", IP, CISCO_UA)]
        assert _watch(lan, ami) == []
        ami.contacts[0] = _contact("1030", IP, CISCO_UA, "6000", "c9")
        assert _watch(lan, ami) == ["1031"]


def test_grandstream_second_account_is_switched_off(lan):
    with TestClient(create_app(lan)) as api:
        admin = login(api, "admin")
        body = _setup(admin, GRAND, "grandstream", "GXP1625")
        url = f"/api/phones/{GRAND}"
        link = admin.get(f"{url}/provisioning").json()
        # Never given: an account entered on the phone by hand is left alone.
        assert "P401" not in _fetch(lan, link, GRAND)
        admin.put(url, json={**body, "accounts": ["1030", "1031"]})
        assert _state(admin, GRAND) == "old"
        text = _fetch(lan, link, GRAND)
        assert "<P401>1</P401>" in text and "<P404>1031</P404>" in text
        admin.put(url, json={**body, "accounts": ["1030"]})
        assert _state(admin, GRAND) == "old"
        for _ in range(2):  # and in every later file
            text = _fetch(lan, link, GRAND)
            assert "<P401>0</P401>" in text and "<P404></P404>" in text
            assert "<P406></P406>" in text and "<P35>1030</P35>" in text
            assert _state(admin, GRAND) == "current"

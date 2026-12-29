"""Web page password of desk phones: API, provisioning, audit log (PostgreSQL + Redis)."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.main import create_app
from rpbx.models import AppSetting, AuditLog, Phone
from rpbx.provisioning import create_prov_app

from .test_provisioning_integration import _flush_limits, _path, lan_settings  # noqa: F401
from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

MAC = "c074ad000001"
PHONE = {"vendor": "grandstream", "model": "GXP1625", "extension": "1021"}
OWN, OTHER, DEFAULT = "Own-pass-1", "Other-pass-2", "Default-pass-3"


@pytest.fixture
def devices(lan_settings, caplog):  # noqa: F811
    _flush_limits(lan_settings)
    with (
        TestClient(create_app(lan_settings)) as api,
        TestClient(create_prov_app(lan_settings), client=("192.0.2.50", 5000)) as prov,
    ):
        admin = login(api, "admin")
        admin.post("/api/extensions", json={"number": "1021", "display_name": "Desk"})
        yield admin, prov
        for secret in (OWN, OTHER, DEFAULT):
            assert secret not in caplog.text


def _state(admin):
    return admin.get("/api/phones").json()[0]["web_password"]


def _fetch(admin, prov):
    link = admin.get(f"/api/phones/{MAC}/provisioning").json()["file_url"]
    answer = prov.get(_path(link))
    assert answer.status_code == 200, answer.text
    return answer.text


def _save(admin, **more):
    answer = admin.put(f"/api/phones/{MAC}", json={**PHONE, **more})
    assert answer.status_code == 200, answer.text
    return answer.json()["web_password"]


def _code(answer):
    return answer.json()["error"]["code"]


def test_own_password_from_the_panel_to_the_phone(devices):
    admin, prov = devices
    created = admin.post("/api/phones", json={"mac": MAC, **PHONE})
    assert created.status_code == 201, created.text
    nothing = {"source": None, "set_at": None, "fetched": False, "earlier": False}
    assert created.json()["web_password"] == nothing
    assert "<P2>" not in _fetch(admin, prov) and _state(admin) == nothing
    assert _code(admin.get(f"/api/phones/{MAC}/web-password")) == "phone.web_password_not_set"

    state = _save(admin, web_password=OWN)
    assert state["source"] == "phone" and not state["fetched"] and not state["earlier"]
    assert f"<P2>{OWN}</P2>" in _fetch(admin, prov) and _state(admin)["fetched"]
    # Not sent, or the same again: nothing changes. A new link does not forget the fetch.
    assert _save(admin)["fetched"] and _save(admin, web_password=OWN)["fetched"]
    admin.post(f"/api/phones/{MAC}/provisioning")
    assert _state(admin)["fetched"]
    assert not _save(admin, web_password=OTHER)["fetched"]
    assert admin.get(f"/api/phones/{MAC}/web-password").json() == {
        "username": "admin", "password": OTHER, "source": "phone",
    }  # fmt: skip

    # The panel's view hides it, the export does not have it, the database has it encrypted.
    view = admin.get(f"/api/phones/{MAC}/config").json()
    assert "<P2>********</P2>" in view["content"] and view["web_password_hidden"]
    assert OTHER not in admin.get("/api/phones/export").text
    assert OTHER not in admin.get("/api/phones").text
    stored = asyncio.run(_query(select(Phone.web_password_enc)))
    assert stored[0] and OTHER not in stored[0]

    # Removed: not in the file any more; the phone keeps what it once fetched.
    assert _save(admin, web_password="") == {**nothing, "earlier": True}
    assert "<P2>" not in _fetch(admin, prov) and _state(admin)["earlier"]


def test_default_password_and_order(devices):
    admin, prov = devices
    admin.post("/api/phones", json={"mac": MAC, **PHONE})
    assert admin.get("/api/settings/phones").json() == {"enabled": False, "set_at": None}
    assert _code(admin.get("/api/settings/phones/web-password")) == "phone.web_password_not_set"
    # It must fit every brand.
    for bad in ("abc123", "Abcdef1-" * 4, "Abc:def-1", ""):
        answer = admin.put("/api/settings/phones", json={"password": bad})
        assert _code(answer) == "phone.invalid_web_password"
    assert admin.put("/api/settings/phones", json={"password": DEFAULT}).json()["enabled"]
    assert admin.get("/api/settings/phones/web-password").json()["password"] == DEFAULT
    assert _state(admin)["source"] == "default" and not _state(admin)["fetched"]
    assert f"<P2>{DEFAULT}</P2>" in _fetch(admin, prov) and _state(admin)["fetched"]
    # The phone's own comes first, and the default again without it.
    assert _save(admin, web_password=OWN)["source"] == "phone"
    assert f"<P2>{OWN}</P2>" in _fetch(admin, prov)
    state = _save(admin, web_password="")
    assert state["source"] == "default" and not state["fetched"]
    # Off: the phone keeps what it has.
    assert not admin.put("/api/settings/phones", json={"password": None}).json()["enabled"]
    assert _state(admin)["source"] is None and _state(admin)["earlier"]
    assert "<P2>" not in _fetch(admin, prov)
    assert not asyncio.run(
        _query(select(AppSetting.key).where(AppSetting.key == "phones.web_password"))
    )


def test_brands_rights_and_audit(devices):
    admin, _ = devices
    phone = {"mac": MAC, **PHONE, "web_password": "abc123"}
    assert admin.post("/api/phones", json=phone).json()["web_password"]["source"] == "phone"
    # Another brand: the stored password must fit it, and goes with a brand without this setting.
    answer = admin.put(f"/api/phones/{MAC}", json={**PHONE, "vendor": "yealink"})
    assert _code(answer) == "phone.invalid_web_password"
    answer = admin.put(f"/api/phones/{MAC}", json={**PHONE, "vendor": "generic"})
    assert answer.json()["web_password"] is None
    for vendor in ("generic", "cisco-79xx"):
        body = {**PHONE, "vendor": vendor, "web_password": OWN}
        assert _code(admin.put(f"/api/phones/{MAC}", json=body)) == "phone.no_web_password"
    assert _save(admin)["source"] is None
    _save(admin, web_password=OWN)
    admin.get(f"/api/phones/{MAC}/web-password")
    made = admin.post("/api/settings/phones/web-password/generate").json()["password"]
    admin.put("/api/settings/phones", json={"password": made})
    admin.get("/api/settings/phones/web-password")
    admin.put("/api/settings/phones", json={"password": None})

    rows = asyncio.run(
        _query(
            select(AuditLog.action + " " + AuditLog.details["change"].as_string())
            .where(AuditLog.details["change"].as_string().is_not(None))
            .order_by(AuditLog.id)
        )
    )
    assert rows == [
        "phone.web_password set",
        "phone.web_password removed",
        "phone.web_password set",
        "settings.phone_web_password set",
        "settings.phone_web_password off",
    ]
    actions = asyncio.run(_query(select(AuditLog.action)))
    assert {"phone.reveal_web_password", "settings.reveal_phone_web_password"} <= set(actions)
    details = str(asyncio.run(_query(select(AuditLog.details))))
    assert OWN not in details and "abc123" not in details and made not in details

    admin.post("/api/auth/logout")
    oper = login(admin, "oper")
    assert oper.get("/api/phones").status_code == 200
    assert oper.get(f"/api/phones/{MAC}/web-password").status_code == 403
    assert oper.put(f"/api/phones/{MAC}", json={**PHONE, "web_password": "x"}).status_code == 403
    for path in ("", "/web-password"):
        assert oper.get(f"/api/settings/phones{path}").status_code == 403
    assert oper.put("/api/settings/phones", json={"password": None}).status_code == 403

"""Phones API and CSV against real PostgreSQL + Redis."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rpbx.main import create_app
from rpbx.models import AuditLog

from .test_trunks_integration import _clean, _query, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def _code(resp):
    return resp.json()["error"]["code"]


def _setup(admin):
    for n in ("1001", "1002"):
        resp = admin.post("/api/extensions", json={"number": n, "display_name": f"Desk {n}"})
        assert resp.status_code == 201, resp.text


def test_phone_lifecycle(client):
    admin = login(client, "admin")
    _setup(admin)
    resp = admin.post(
        "/api/phones",
        json={
            "mac": "00:15:65:AB:CD:EF",
            "vendor": "Yealink",
            "model": "T54W",
            "extension": "1001",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["mac"] == "001565abcdef" and resp.json()["vendor"] == "yealink"
    assert _code(admin.post("/api/phones", json={"mac": "001565ABCDEF", "vendor": "generic"})) == (
        "phone.exists"
    )
    # One phone per extension; unknown extension; bad vendor.
    other = {"mac": "c0:74:ad:00:00:01", "vendor": "grandstream", "extension": "1001"}
    assert _code(admin.post("/api/phones", json=other)) == "phone.extension_taken"
    assert _code(admin.post("/api/phones", json={**other, "extension": "1999"})) == (
        "phone.unknown_extension"
    )
    assert _code(admin.post("/api/phones", json={**other, "vendor": "x"})) == "phone.invalid_vendor"
    assert admin.post("/api/phones", json={**other, "extension": None}).status_code == 201
    status = admin.get("/api/status/extensions").json()["items"]
    assert [e["number"] for e in status if e["has_phone"]] == ["1001"]

    # Saving a phone with its own extension again is fine; moving it is fine.
    resp = admin.put(
        "/api/phones/00-15-65-ab-cd-ef",
        json={"vendor": "yealink", "model": "T54W", "extension": "1002", "label": "Boss"},
    )
    assert resp.status_code == 200 and resp.json()["extension"] == "1002", resp.text
    items = admin.get("/api/phones").json()
    assert [p["mac"] for p in items] == ["001565abcdef", "c074ad000001"]  # extension first

    # An extension with a phone cannot be deleted.
    resp = admin.delete("/api/extensions/1002")
    assert resp.status_code == 409 and "phone 00:15:65:AB:CD:EF" in resp.json()["error"]["message"]
    assert admin.delete("/api/phones/001565abcdef").status_code == 204
    assert _code(admin.delete("/api/phones/001565abcdef")) == "phone.not_found"
    assert admin.delete("/api/extensions/1002").status_code == 204

    actions = asyncio.run(_query(select(AuditLog.action).where(AuditLog.action.like("phone.%"))))
    assert sorted(actions) == ["phone.create", "phone.create", "phone.delete", "phone.update"]


def test_operator_reads_only(client):
    admin = login(client, "admin")
    _setup(admin)
    admin.post("/api/phones", json={"mac": "001565abcdef", "vendor": "yealink"})
    client.post("/api/auth/logout")
    oper = login(client, "oper")
    assert len(oper.get("/api/phones").json()) == 1
    assert oper.get("/api/phones/export").status_code == 200
    assert (
        oper.post("/api/phones", json={"mac": "001565abcd00", "vendor": "yealink"}).status_code
        == 403
    )
    assert oper.delete("/api/phones/001565abcdef").status_code == 403


def _upload(client, body, dry_run):
    return client.post(
        "/api/phones/import",
        params={"dry_run": str(dry_run).lower()},
        files={"file": ("phones.csv", body.encode(), "text/csv")},
    )


def test_csv_import_export(client):
    admin = login(client, "admin")
    _setup(admin)
    bad = (
        "mac,vendor,model,extension,label\n"
        "00:15:65:00:00:01,yealink,T31P,1001,Desk\n"
        "00:15:65:00:00:01,yealink,,,\n"
        "nope,polycom,,1999,\n"
        "00:15:65:00:00:02,grandstream,,1001,\n"
    )
    report = _upload(admin, bad, dry_run=True).json()
    assert report["valid_rows"] == 1
    codes = sorted((e["row"], e["code"]) for e in report["errors"])
    assert codes == [
        (2, "phone.duplicate_in_file"),
        (3, "phone.invalid_mac"),
        (3, "phone.invalid_vendor"),
        (3, "phone.unknown_extension"),
        (4, "phone.duplicate_in_file"),
    ]
    assert _upload(admin, bad, dry_run=False).status_code == 422
    assert admin.get("/api/phones").json() == []

    good = "MAC,Vendor,Model,Extension\n00:15:65:00:00:01,yealink,T31P,1001\n0015.6500.0003,cisco-mpp,CP-8841-3PCC,\n"
    assert _upload(admin, good, dry_run=False).json()["created"] == 2
    assert _upload(admin, good, dry_run=True).json()["errors"][0]["code"] == "phone.exists"
    csv = admin.get("/api/phones/export").text
    assert (
        csv.splitlines()[0].lstrip("\ufeff")
        == "mac,vendor,model,extension,label,firmware,more_extensions"
    )
    assert "00:15:65:00:00:01,yealink,T31P,1001,,,\n" in csv.replace("\r\n", "\n")
    assert _code(_upload(admin, "vendor\nyealink\n", dry_run=True)) == "csv.missing_columns"
    template = admin.get("/api/phones/import/template").text
    assert template.lstrip("\ufeff").startswith(
        "mac,vendor,model,extension,label,firmware,more_extensions"
    )


def test_config_file_is_rendered_and_audited(settings):
    settings.pbx_address = "192.0.2.10"
    with TestClient(create_app(settings)) as client:
        admin = login(client, "admin")
        _setup(admin)
        admin.post(
            "/api/phones", json={"mac": "001565abcdef", "vendor": "yealink", "extension": "1001"}
        )
        admin.post("/api/phones", json={"mac": "c074ad000001", "vendor": "grandstream"})
        password = admin.get("/api/extensions/1001/secret").json()["password"]
        resp = admin.get("/api/phones/001565abcdef/config")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["file_name"] == "001565abcdef.cfg"
        assert f"account.1.password = {password}" in body["content"]
        assert "account.1.sip_server.1.address = 192.0.2.10" in body["content"]
        assert _code(admin.get("/api/phones/c074ad000001/config")) == "phone.no_extension"
        client.post("/api/auth/logout")
        assert login(client, "oper").get("/api/phones/001565abcdef/config").status_code == 403
    actions = asyncio.run(
        _query(select(AuditLog.action).where(AuditLog.action == "phone.view_config"))
    )
    assert actions == ["phone.view_config"]


def test_several_extensions(client):
    admin = login(client, "admin")
    for n in ("1001", "1002", "1003"):
        admin.post("/api/extensions", json={"number": n, "display_name": f"Desk {n}"})
    gxp = {"vendor": "grandstream", "model": "GXP1625"}
    url = "/api/phones/c074ad000001"
    body = {**gxp, "accounts": ["1001", "1002"]}
    resp = admin.post("/api/phones", json={"mac": "c074ad000001", **body})
    assert resp.status_code == 201, resp.text
    out = resp.json()
    assert out["extension"] == "1001" and out["accounts"] == ["1001", "1002"]
    assert out["max_accounts"] == 2

    # On one phone at most, and there only once; no more than the model has.
    other = {"mac": "c074ad000002", **gxp}
    for sent, code in (
        ({"extension": "1002"}, "phone.extension_taken"),
        ({"accounts": ["1003", "1003"]}, "phone.extension_twice"),
        ({"accounts": ["1003", "1999"]}, "phone.unknown_extension"),
        ({"accounts": ["1003", None, "1004"]}, "phone.unknown_extension"),
    ):
        assert _code(admin.post("/api/phones", json={**other, **sent})) == code
    resp = admin.post("/api/phones", json={**other, "model": "GXP1610", "accounts": [None, "1003"]})
    assert _code(resp) == "phone.too_many_accounts"
    resp = admin.put(url, json={"vendor": "grandstream", "model": "GXP1610", "extension": "1001"})
    assert _code(resp) == "phone.too_many_accounts"  # nothing is dropped without a word
    assert admin.get("/api/phones").json()[0]["accounts"] == ["1001", "1002"]

    # A client that knows only "extension" changes account 1 only.
    assert admin.put(url, json={**gxp, "extension": "1003"}).json()["accounts"] == ["1003", "1002"]
    assert _code(admin.put(url, json={**gxp, "extension": "1002"})) == "phone.extension_twice"
    assert admin.put(url, json={**gxp, "extension": None}).json()["accounts"] == [None, "1002"]
    status = admin.get("/api/status/extensions").json()["items"]
    assert [e["number"] for e in status if e["has_phone"]] == ["1002"]
    resp = admin.delete("/api/extensions/1002")
    assert resp.status_code == 409 and "phone C0:74:AD:00:00:01" in resp.json()["error"]["message"]
    # Two accounts change places.
    admin.put(url, json={**gxp, "accounts": ["1001", "1002"]})
    swapped = admin.put(url, json={**gxp, "accounts": ["1002", "1001"]})
    assert swapped.status_code == 200 and swapped.json()["accounts"] == ["1002", "1001"]

    csv = admin.get("/api/phones/export").text.replace("\r\n", "\n")
    assert "C0:74:AD:00:00:01,grandstream,GXP1625,1002,,,1001\n" in csv
    assert admin.put(url, json={**gxp, "accounts": ["1002"]}).json()["accounts"] == ["1002"]
    assert admin.delete("/api/extensions/1001").status_code == 204
    assert admin.delete(url).status_code == 204
    assert admin.delete("/api/extensions/1002").status_code == 204


def test_csv_with_several_extensions(client):
    admin = login(client, "admin")
    _setup(admin)
    head = "mac,vendor,model,extension,label,firmware,more_extensions\n"
    bad = head + (
        "c074ad000001,grandstream,GXP1625,1001,,,1001\n"
        "c074ad000002,grandstream,GXP1610,1001,,,1002\n"
        "c074ad000003,grandstream,GXP1625,1001,,,1999\n"
        "c074ad000004,grandstream,GXP1625,1001,,,1002\n"
        "c074ad000005,grandstream,GXP1625,1002,,,\n"
    )
    errors = _upload(admin, bad, dry_run=True).json()["errors"]
    assert [(e["row"], e["field"], e["code"]) for e in errors] == [
        (1, "more_extensions", "phone.extension_twice"),
        (2, "more_extensions", "phone.too_many_accounts"),
        (2, "extension", "phone.duplicate_in_file"),
        (3, "more_extensions", "phone.unknown_extension"),
        (3, "extension", "phone.duplicate_in_file"),
        (4, "extension", "phone.duplicate_in_file"),
        (4, "more_extensions", "phone.duplicate_in_file"),
        (5, "extension", "phone.duplicate_in_file"),
    ]
    good = head + "c074ad000001,grandstream,GXP1625,1001,,,1002\n"
    assert _upload(admin, good, dry_run=False).json()["created"] == 1
    assert admin.get("/api/phones").json()[0]["accounts"] == ["1001", "1002"]
    exported = admin.get("/api/phones/export").text
    admin.delete("/api/phones/c074ad000001")
    assert _upload(admin, exported, dry_run=False).json()["created"] == 1  # as it came out
    assert admin.get("/api/phones").json()[0]["accounts"] == ["1001", "1002"]

"""HTTPS on the LAN: Secure cookie, access check for the web server, certificate at start-up."""

import ipaddress
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rpbx import tls
from rpbx.main import create_app

from .test_trunks_integration import PW, _clean, _schema, login  # noqa: F401

pytestmark = pytest.mark.integration

LAN = "192.0.2.0/24"
BODY = {"username": "admin", "password": PW}


@pytest.fixture
def app(settings):
    settings.lan_cidr = LAN
    return create_app(settings)


def _login(app, peer, headers=None):
    with TestClient(app, client=(peer, 5000)) as c:
        r = c.post("/api/auth/login", json=BODY, headers=headers or {})
    assert r.status_code == 200
    return r.headers["set-cookie"].lower()


def test_cookie_is_secure_over_https_only(app):
    assert "; secure" in _login(app, "127.0.0.1", {"X-Forwarded-Proto": "https"})
    assert "; secure" not in _login(app, "127.0.0.1", {"X-Forwarded-Proto": "http"})
    assert "; secure" not in _login(app, "127.0.0.1")
    # Only the web server on this host is believed.
    assert "; secure" not in _login(app, "192.0.2.5", {"X-Forwarded-Proto": "https"})


@pytest.mark.parametrize(("address", "code"), [("192.0.2.5", 204), ("198.51.100.5", 403)])
def test_access_follows_the_management_networks(app, address, code):
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        assert c.get("/api/access", headers={"X-Real-IP": address}).status_code == code
        assert c.get("/api/access").status_code == 204  # the server itself


@pytest.mark.parametrize("on", [True, False])
def test_certificate_is_made_only_when_https_is_on(settings, tmp_path, on):
    settings.lan_cidr = LAN
    settings.panel_https = on
    settings.tls_dir = str(tmp_path)
    panel = tmp_path / "server" / "panel.pem"
    with TestClient(create_app(settings)):
        end = time.monotonic() + (5 if on else 0.5)
        while not panel.exists() and time.monotonic() < end:
            time.sleep(0.05)
    assert panel.exists() is on


URL = "/api/settings/certificate"


@pytest.fixture
def https(settings, tmp_path, monkeypatch):
    """HTTPS on, for a device whose identity the test can change."""
    device = {"who": tls.Identity("pbx", (ipaddress.IPv4Address("192.0.2.10"),))}

    async def identity(_db, _settings):
        return device["who"]

    monkeypatch.setattr(tls, "identity", identity)
    settings.lan_cidr = LAN
    settings.panel_https = True
    settings.tls_dir = str(tmp_path)
    with TestClient(create_app(settings), client=("127.0.0.1", 5000)) as c:
        end = time.monotonic() + 5
        while not (tmp_path / "server" / "panel.pem").exists() and time.monotonic() < end:
            time.sleep(0.05)
        yield c, device


def test_page_offers_a_new_ca_after_an_address_change(https):
    client, device = https
    login(client, "admin")
    first = client.get(URL).json()
    assert first["https"] and not first["own"] and first["problems"] == []
    assert first["names"] == ["pbx"] and first["addresses"] == ["192.0.2.10"]
    ca = client.get(f"{URL}/ca")
    assert ca.text.startswith("-----BEGIN CERTIFICATE") and "PRIVATE" not in ca.text
    device["who"] = tls.Identity("pbx", (ipaddress.IPv4Address("192.0.2.20"),))
    changed = client.get(URL).json()
    assert changed["problems"] == ["address_changed"]
    assert changed["device_addresses"] == ["192.0.2.20"]
    fresh = client.post(f"{URL}/new-ca").json()
    assert fresh["problems"] == [] and fresh["addresses"] == ["192.0.2.20"]
    assert fresh["ca_fingerprint"] != first["ca_fingerprint"]


def test_own_certificate_over_the_api(https, settings):
    client, device = https
    login(client, "admin")
    ca, ca_key = tls.make_ca(device["who"], tls.dt.datetime.now(tls.dt.UTC))
    pem = tls.make_panel_pem(device["who"], ca, ca_key, tls.dt.datetime.now(tls.dt.UTC)).decode()
    cut = pem.index("-----BEGIN CERTIFICATE")
    r = client.put(f"{URL}/own", json={"certificate": pem[cut:], "key": pem[:cut]})
    assert r.status_code == 200 and r.json()["own"] is True
    assert "PRIVATE" not in r.text
    assert (Path(settings.tls_dir) / "server" / "panel.pem").read_text() == pem
    bad = client.put(f"{URL}/own", json={"certificate": "x", "key": pem[:cut]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "certificate.invalid"
    assert client.get(URL).json()["own"] is True
    assert client.delete(f"{URL}/own").json()["own"] is False


def test_operator_only_reads(https):
    client, _ = https
    login(client, "oper")
    assert client.get(URL).status_code == 200
    assert client.post(f"{URL}/new-ca").status_code == 403
    assert client.put(f"{URL}/own", json={"certificate": "x", "key": "x"}).status_code == 403
    assert client.delete(f"{URL}/own").status_code == 403


def test_https_off(client):
    login(client, "admin")
    assert client.get(URL).json()["https"] is False
    r = client.post(f"{URL}/new-ca")
    assert r.status_code == 409 and r.json()["error"]["code"] == "certificate.https_off"

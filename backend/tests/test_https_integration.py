"""HTTPS on the LAN: Secure cookie, access check for the web server, certificate at start-up."""

import time

import pytest
from fastapi.testclient import TestClient

from rpbx.main import create_app

from .test_trunks_integration import PW, _clean, _schema  # noqa: F401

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

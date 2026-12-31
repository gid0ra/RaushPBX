"""The list of permissions the panel gets is what the API really allows."""

import re

import pytest
from fastapi.routing import APIRoute

from rpbx.permissions import ALL, ROLES
from tests.test_auth_integration import _clean, login  # noqa: F401 (fixture: users admin, oper)

pytestmark = pytest.mark.integration

# Before or without signing in, or only about the own session.
OPEN = {
    "/api/health",
    "/api/access",
    "/api/installation",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/me",
    "/api/setup",
    "/api/setup/backup",
    "/api/setup/check",
    "/api/setup/restore",
    "/api/setup/voices",
    "/api/setup/voices/{voice}/sample",
}


def _permissions(dependant) -> set[str]:
    own = getattr(dependant.call, "permission", None)
    return {own} - {None} | {p for d in dependant.dependencies for p in _permissions(d)}


def _api_routes(routes, prefix="") -> list[tuple[str, APIRoute]]:
    found = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append((prefix + route.path, route))
        elif router := getattr(route, "original_router", None):  # included in the app
            found += _api_routes(router.routes, "/api")
    return found


def _routes(app) -> list[tuple[str, str, str]]:
    found = []
    seen = set()
    for path, route in _api_routes(app.routes):
        seen.add(path)
        if path in OPEN:
            continue
        permissions = _permissions(route.dependant)
        assert len(permissions) == 1, f"{path} asks for {permissions or 'no permission'}"
        found += [(method, path, *permissions) for method in route.methods]
    assert seen >= set(app.openapi()["paths"]), "routes were missed"
    return found


def test_every_route_asks_for_one_permission(app):
    routes = _routes(app)
    assert len(routes) > 80
    assert {p for _, _, p in routes} == ALL


@pytest.mark.parametrize(("username", "role"), [("admin", "admin"), ("oper", "operator")])
def test_the_list_is_what_the_api_allows(app, client, username, role):
    assert login(client, username).status_code == 200
    mine = client.get("/api/auth/me").json()["permissions"]
    assert set(mine) == ROLES[role]
    for method, path, permission in _routes(app):
        url = re.sub(r"\{[^}]*\}", "1", path)
        if permission not in mine:
            resp = client.request(method, url)
            assert resp.status_code == 403, f"{method} {path}: {resp.status_code}"
            assert resp.json()["error"]["code"] == "auth.forbidden"
        elif method == "GET":
            assert client.get(url).status_code not in (401, 403), path


def test_the_operator_is_read_only():
    assert all(p.endswith(".view") for p in ROLES["operator"])
    assert ROLES["admin"] == ALL

"""The list of permissions the panel gets is what the API really allows."""

import re
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute

from rpbx.auth.deps import current_user
from rpbx.permissions import ADMIN_ONLY, ALL, GRANTABLE, ROLES, VIEW, complete, of_role
from tests.test_auth_integration import (  # noqa: F401 (fixtures: users admin, oper)
    _clean,
    _schema,
    login,
)

pytestmark = pytest.mark.integration

# Before or without signing in, or only about the own session.
OPEN = {
    "/api/health",
    "/api/access",
    "/api/installation",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/me",
    "/api/auth/password",  # only one's own
    "/api/auth/confirm",  # only one's own
    "/api/setup",
    "/api/setup/backup",
    "/api/setup/check",
    "/api/setup/restore",
    "/api/setup/voices",
    "/api/setup/voices/{voice}/sample",
}


def _permissions(dependant) -> set[tuple[str, ...]]:
    own = getattr(dependant.call, "permissions", None)
    return {own} - {None} | {p for d in dependant.dependencies for p in _permissions(d)}


def _api_routes(routes, prefix="") -> list[tuple[str, APIRoute]]:
    found = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append((prefix + route.path, route))
        elif router := getattr(route, "original_router", None):  # included in the app
            found += _api_routes(router.routes, "/api")
    return found


def _routes(app) -> list[tuple[str, str, set[str]]]:
    """Method, address, and the permissions of which one is enough."""
    found = []
    seen = set()
    for path, route in _api_routes(app.routes):
        seen.add(path)
        if path in OPEN:
            continue
        permissions = _permissions(route.dependant)
        assert len(permissions) == 1, f"{path} asks for {permissions or 'no permission'}"
        url = re.sub(r"\{[^}]*\}", "1", path)
        found += [(method, url, set(*permissions)) for method in route.methods]
    assert seen >= set(app.openapi()["paths"]), "routes were missed"
    return found


def test_every_route_asks_for_a_permission(app):
    routes = _routes(app)
    assert len(routes) > 80
    assert set().union(*(p for _, _, p in routes)) == ALL


def test_one_choice_of_permissions_is_rare(app):
    """Where one of several permissions is enough, each of them is meant to open the route."""
    assert {url: p for _, url, p in _routes(app) if len(p) > 1} == {
        "/api/music": {"sounds.view", "queues.view"},
        "/api/names": {p for p in VIEW if p not in ("dashboard.view", "settings.view")},
        "/api/prompts": {"settings.view", "sounds.manage"},
        "/api/prompts/samples/1": {"settings.view", "sounds.manage"},
        "/api/settings/call-records": {"reports.view", "settings.view"},
        "/api/settings/calls": {"settings.view", "routes.view", "hours.view", "queues.view"},
        "/api/settings/reports": {"reports.view", "settings.view"},
        "/api/settings/phones/web-password/generate": {"system.settings", "phones.manage"},
        "/api/status": {"dashboard.view", "system.settings"},
        "/api/status/extensions": {"dashboard.view", "extensions.view"},
        "/api/status/trunks": {"dashboard.view", "trunks.view"},
        "/api/voicemail/1/messages": {"voicemail.manage", "voicemail.listen"},
        "/api/voicemail/1/messages/1/heard": {"voicemail.manage", "voicemail.listen"},
    }


def test_each_permission_alone_opens_only_its_routes(app, client):
    """Without what ``rpbx.permissions.complete`` adds: every route asks for itself."""
    alone = SimpleNamespace(id=0, username="x", role="x", permissions=[])
    app.dependency_overrides[current_user] = lambda: alone
    routes = _routes(app)
    for permission in sorted(ALL):
        alone.permissions = [permission]
        closed = [(method, url) for method, url, enough in routes if permission not in enough]
        assert len(closed) < len(routes)
        for method, url in closed:
            resp = client.request(method, url)
            assert resp.status_code == 403, f"{permission}: {method} {url}: {resp.status_code}"


@pytest.mark.parametrize(("username", "role"), [("admin", "admin"), ("oper", "operator")])
def test_the_list_is_what_the_api_allows(app, client, username, role):
    assert login(client, username).status_code == 200
    mine = client.get("/api/auth/me").json()["permissions"]
    assert set(mine) == ROLES[role]
    for method, url, enough in _routes(app):
        if not enough.intersection(mine):
            resp = client.request(method, url)
            assert resp.status_code == 403, f"{method} {url}: {resp.status_code}"
            assert resp.json()["error"]["code"] == "auth.forbidden"
        elif method == "GET":
            assert client.get(url).status_code not in (401, 403), url


def test_the_fixed_roles():
    assert all(p.endswith(".view") for p in ROLES["operator"])
    assert ROLES["admin"] == ALL
    assert not GRANTABLE & ADMIN_ONLY


def test_seeing_comes_with_changing():
    assert complete(["queues.manage"]) == {"queues.manage", "queues.view"}
    assert complete(["voicemail.listen"]) == {"voicemail.listen", "voicemail.view"}
    assert complete(["system.update"]) == {"system.update", "settings.view"}
    assert complete(["users.manage"]) == {"users.manage"}
    assert complete(GRANTABLE) == GRANTABLE


def test_a_stored_list_never_gives_more_than_a_role_may_have():
    """Such as a permission of another version, or one that only admin has."""
    assert of_role("r1", ["hours.view", "backups.restore", "system.manage"]) == {"hours.view"}
    assert of_role("operator", ["users.manage"]) == ROLES["operator"]

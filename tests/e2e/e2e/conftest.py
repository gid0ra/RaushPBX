"""Fixtures for the end-to-end tests: logged-in API clients, AMI, the test data (created
before the first test, removed after the last) and the results table."""

from __future__ import annotations

import contextlib
import json
import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from e2e import lib
from e2e.lib import (
    DID_CLOSED,
    DID_EXT,
    DID_MENU,
    DID_OPEN,
    EXT_FIRST,
    EXT_LAST,
    GROUP_HUNT,
    GROUP_RINGALL,
    MENU,
    PREFIX,
    QUEUE,
    ROUTE,
    SCHEDULE_PREFIX,
    SIM_PASSWORD,
    TRUNK,
    Ami,
    Api,
)

EXTENSIONS = [str(n) for n in range(EXT_FIRST, EXT_LAST + 1)]
VOICEMAIL_EXT, VOICEMAIL_PIN = "1917", "4826"
INTERNAL_ONLY_EXT = "1918"  # call permission "internal": no outside calls
TEST_DIDS = (DID_EXT, DID_MENU, DID_OPEN, DID_CLOSED)

# Calls the tests made, for the call records check: dicts with from/to/direction/result.
CALLS: list[dict] = []
RESULTS: list[dict] = []


def pytest_configure(config):
    config.addinivalue_line("markers", "item(n): the item of the test plan (1-11)")
    config.addinivalue_line("markers", "after_restart: runs after the containers restarted")


# ----------------------------------------------------------------------------- clients
@pytest.fixture(scope="session")
def admin() -> Api:
    return Api(os.environ["E2E_ADMIN_USER"], os.environ["E2E_ADMIN_PASSWORD"])


@pytest.fixture(scope="session")
def operator() -> Api:
    return Api(os.environ["E2E_OPERATOR_USER"], os.environ["E2E_OPERATOR_PASSWORD"])


@pytest.fixture(scope="session")
def ami():
    a = Ami(8483, "rpbx", os.environ["E2E_AMI_SECRET"])
    yield a
    a.close()


@pytest.fixture(scope="session")
def sim():
    """AMI of the trunk simulator (rpbx_trunksim)."""
    a = Ami(
        int(os.environ.get("E2E_SIM_AMI_PORT", "5091")), "e2e", os.environ["E2E_SIM_AMI_SECRET"]
    )
    yield a
    a.close()


# ----------------------------------------------------------------------------- test data
def _cleanup(api: Api) -> None:
    """Remove the test data (also leftovers of an earlier run). Only these numbers/names."""
    for did in TEST_DIDS:
        api.delete(f"/inbound-routes/{did}")
    api.delete(f"/outbound-routes/{ROUTE}")
    for number in (MENU,):
        api.delete(f"/menus/{number}")
    for number in (GROUP_RINGALL, GROUP_HUNT):
        api.delete(f"/ring-groups/{number}")
    api.delete(f"/queues/{QUEUE}")
    for s in api.get("/schedules"):
        if s["name"].startswith(SCHEDULE_PREFIX):
            api.delete(f"/schedules/{s['id']}")
    for p in api.get("/phones"):
        if set(p["accounts"]) & set(EXTENSIONS):
            api.delete(f"/phones/{p['mac']}")
    for number in EXTENSIONS:
        api.delete(f"/extensions/{number}")
    api.delete(f"/trunks/{TRUNK}")


def _guard(api: Api) -> None:
    """Refuse to run if a test number is used by something that is not test data."""
    items = api.get("/extensions", params={"page_size": 200})["items"]
    for e in items:
        if e["number"] in EXTENSIONS and not e["display_name"].startswith("E2E "):
            pytest.exit(f"extension {e['number']} exists and is not test data: not touching it", 3)


@pytest.fixture(scope="session")
def data(admin: Api, sim: Ami):
    """All test data, created through the panel API (as an admin would)."""
    _guard(admin)
    out: dict = {"passwords": {}}
    existing = {e["number"] for e in admin.get("/extensions", params={"page_size": 200})["items"]}
    if os.environ.get("E2E_REUSE_DATA") == "1" and set(EXTENSIONS) <= existing:
        # A later phase of the same run (after the restart, the panel): the data is there.
        for number in EXTENSIONS:
            out["passwords"][number] = admin.get(f"/extensions/{number}/secret")["password"]
        try:
            yield out
        finally:
            if os.environ.get("E2E_KEEP_DATA") != "1":
                with contextlib.suppress(Exception):
                    _cleanup(admin)
                    admin.apply()
        return
    _cleanup(admin)
    try:
        for number in EXTENSIONS:
            body = {"number": number, "display_name": f"E2E {number}"}
            if number == VOICEMAIL_EXT:
                body |= {"voicemail": True, "voicemail_pin": VOICEMAIL_PIN}
            if number == INTERNAL_ONLY_EXT:
                body["call_permission"] = "internal"
            out["passwords"][number] = admin.post("/extensions", body)["password"]
        admin.post(
            "/trunks",
            {
                "name": TRUNK,
                "label": "E2E trunk simulator",
                "type": "registration",
                "host": "127.0.0.1",
                "port": 5090,
                "username": "9000",
                "password": SIM_PASSWORD,
            },
        )
        admin.post(
            "/outbound-routes",
            {
                "name": ROUTE,
                "label": "E2E to the trunk simulator",
                "position": 9999,
                "patterns": [{"prefix": PREFIX, "match": "X."}],
                "trunks": [TRUNK],
            },
        )
        always = [
            {
                "days": ["sat", "sun", "mon", "tue", "wed", "thu", "fri"],
                "start": "00:00",
                "end": "24:00",
            }
        ]
        open_s = admin.post("/schedules", {"name": f"{SCHEDULE_PREFIX}open", "ranges": always})
        today = datetime.now(ZoneInfo(open_s["timezone"])).date()
        closed_s = admin.post(
            "/schedules",
            {
                "name": f"{SCHEDULE_PREFIX}closed",
                "ranges": always,
                "holidays": [
                    {"date": (today + timedelta(days=d)).isoformat(), "label": "E2E"}
                    for d in (-1, 0, 1)  # covers a date change during the run
                ],
            },
        )
        out["schedules"] = (open_s, closed_s)
        admin.post(
            "/ring-groups",
            {
                "number": GROUP_RINGALL,
                "name": "E2E ring all",
                "members": ["1902", "1903"],
                "strategy": "ringall",
                "ring_time": 15,
                "fallback": {"type": "hangup"},
            },
        )
        admin.post(
            "/ring-groups",
            {
                "number": GROUP_HUNT,
                "name": "E2E hunt",
                "members": ["1904", "1905"],
                "strategy": "hunt",
                "ring_time": 5,
                "fallback": {"type": "hangup"},
            },
        )
        admin.post(
            "/queues",
            {
                "number": QUEUE,
                "name": "E2E queue",
                "members": ["1906", "1908"],
                "strategy": "ringall",
                "ring_time": 10,
                "max_wait": 60,
                "fallback": {"type": "hangup"},
            },
        )
        admin.post(
            "/menus",
            {
                "number": MENU,
                "name": "E2E menu",
                "timeout": 4,
                "tries": 2,
                "direct_dial": True,
                "options": [
                    {"key": "1", "type": "extension", "target": "1901"},
                    {"key": "2", "type": "group", "target": GROUP_RINGALL},
                ],
                "fallback": {"type": "hangup"},
            },
        )
        admin.post(
            "/inbound-routes",
            {
                "did": DID_EXT,
                "label": "E2E to 1901",
                "destination": {"type": "extension", "target": "1901"},
            },
        )
        admin.post(
            "/inbound-routes",
            {"did": DID_MENU, "label": "E2E menu", "destination": {"type": "menu", "target": MENU}},
        )
        for did, sched in ((DID_OPEN, open_s), (DID_CLOSED, closed_s)):
            admin.post(
                "/inbound-routes",
                {
                    "did": did,
                    "label": f"E2E hours {sched['name']}",
                    "destination": {"type": "extension", "target": "1909"},
                    "schedule_id": sched["id"],
                    "closed_destination": {"type": "extension", "target": "1910"},
                },
            )
        admin.apply()
        # The trunk registers at the simulator.
        lib.wait_for(
            lambda: (
                any(
                    t["name"] == TRUNK and t.get("registration") in ("registered", "Registered")
                    for t in admin.get("/status/trunks")["items"]
                )
                or "Registered" in _reg_line(admin)
            ),
            90,  # a trunk left from an interrupted run may still be in its retry wait
            1,
            "trunk registration at the simulator",
        )
        yield out
    finally:
        if os.environ.get("E2E_KEEP_DATA") != "1":
            with contextlib.suppress(Exception):
                _cleanup(admin)
                admin.apply()


def _reg_line(api: Api) -> str:
    try:
        return json.dumps(api.get("/status/trunks"))
    except Exception:
        return ""


@pytest.fixture
def pw(data) -> dict[str, str]:
    return data["passwords"]


# ----------------------------------------------------------------------------- results
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" or (rep.when == "setup" and rep.outcome != "passed"):
        mark = item.get_closest_marker("item")
        reason = ""
        if rep.outcome == "failed":
            reason = str(
                rep.longrepr.reprcrash.message
                if hasattr(rep.longrepr, "reprcrash")
                else rep.longrepr
            )
        elif rep.outcome == "skipped":
            reason = str(rep.longrepr[2]) if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
        RESULTS.append(
            {
                "item": mark.args[0] if mark else "",
                "test": item.name,
                "title": (item.function.__doc__ or item.name).strip().splitlines()[0],
                "outcome": rep.outcome,
                "reason": reason.replace("\n", " ")[:300],
                "details": getattr(item, "e2e_details", ""),
            }
        )


def pytest_sessionfinish(session, exitstatus):
    lib.OUT.mkdir(parents=True, exist_ok=True)
    name = os.environ.get("E2E_RESULTS", "results")
    (lib.OUT / f"{name}.json").write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1))


def note(request, text: str) -> None:
    """Extra details for the results table (measurements, what was checked)."""
    request.node.e2e_details = (getattr(request.node, "e2e_details", "") + " " + text).strip()


def record_call(**kw) -> None:
    CALLS.append(kw | {"at": time.time()})

"""The panel in a real browser (Playwright, Chromium): every page in Persian and English,
light and dark, desktop and mobile; create/edit/delete as admin; read-only operator;
console errors, untranslated text, right-to-left layout and contrast. Plan items 9-11."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from e2e import lib
from e2e.conftest import note
from e2e.contrast import JS as CONTRAST

pytestmark = pytest.mark.usefixtures("data")

WEB = os.environ.get("E2E_WEB", "http://127.0.0.1:8480")
LOCALES = Path(os.environ.get("E2E_LOCALES", "/locales"))
SHOTS = lib.OUT / "screens"
PAGES = {
    "dashboard": "/",
    "extensions": "/extensions",
    "extension-panel": "/extensions?n=1900",
    "phones": "/phones",
    "trunks": "/trunks",
    "routes": "/routes",
    "menus": "/menus",
    "ring-groups": "/ring-groups",
    "queues": "/queues",
    "voicemail": "/voicemail",
    "sounds": "/sounds",
    "music": "/music",
    "hours": "/hours",
    "reports": "/reports",
    "reports-queues": "/reports/queues",
    "reports-extensions": "/reports/extensions",
    "reports-hours": "/reports/hours",
    "reports-trends": "/reports/trends",
    "calls": "/calls",
    "system": "/system",
    "system-update": "/system/update",
    "system-network": "/system/network",
    "system-backups": "/system/backups",
    "system-calls": "/system/calls",
    "system-prompts": "/system/prompts",
    "not-found": "/no-such-page",
}
VIEWPORTS = {"desktop": {"width": 1366, "height": 900}, "mobile": {"width": 390, "height": 844}}
ADMIN = (os.environ["E2E_ADMIN_USER"], os.environ["E2E_ADMIN_PASSWORD"])
OPERATOR = (os.environ["E2E_OPERATOR_USER"], os.environ["E2E_OPERATOR_PASSWORD"])


def _locale(code: str) -> dict:
    return json.loads((LOCALES / f"{code}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def new_page(browser, lang="en", theme="light", viewport="desktop", mobile=False) -> tuple:
    ctx = browser.new_context(
        viewport=VIEWPORTS[viewport],
        is_mobile=viewport == "mobile",
        has_touch=viewport == "mobile",
        device_scale_factor=1,
    )
    ctx.add_init_script(
        f"localStorage.setItem('rpbx.lang', '{lang}'); localStorage.setItem('rpbx.theme', '{theme}');"
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on(
        "console",
        lambda m: (
            errors.append(f"console.{m.type}: {m.text} [{m.location.get('url', '')}]")
            if m.type == "error"
            else None
        ),
    )
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    return ctx, page, errors


def login(page: Page, user: tuple[str, str], lang="en"):
    page.goto(f"{WEB}/login")
    t = _locale(lang)
    page.get_by_label(t["login.username"]).fill(user[0])
    page.get_by_label(t["login.password"]).fill(user[1])
    page.get_by_role("button", name=t["login.submit"]).click()
    expect(page.get_by_test_id("current-user")).to_have_text(user[0], timeout=15000)


def logout(page: Page, lang="en"):
    t = _locale(lang)
    menu = page.get_by_role("button", name=t["nav.open"])
    if menu.is_visible():  # small screens: the menu is behind a button
        menu.click()
    page.get_by_test_id("current-user").click()  # the user menu
    page.get_by_role("button", name=t["auth.logout"]).click()
    page.wait_for_url(re.compile(r"/login"), timeout=10000)


# --------------------------------------------------------------------------- the sweep
KEY_RX = re.compile(r"\b[a-z][a-zA-Z]+(?:\.[a-zA-Z0-9_-]+){1,3}\b")


def _page_checks(page: Page, lang: str, en: dict, fa: dict) -> dict:
    """What a page shows: untranslated text and layout problems."""
    text = page.locator("body").inner_text()
    keys = sorted({k for k in KEY_RX.findall(text) if k in en})
    english = []
    if lang == "fa":
        for k, v in en.items():
            plain = re.sub(r"\{\{\w+\}\}", "", v).strip()
            if len(plain) >= 12 and " " in plain and plain in text and fa.get(k) != v:
                english.append(plain[:60])
    layout = page.evaluate(
        """() => {
        const html = document.documentElement;
        const vw = window.innerWidth;
        const out = {lang: html.lang, dir: html.dir, overflow: html.scrollWidth - vw, outside: []};
        for (const el of document.querySelectorAll('header *, main *')) {
          const r = el.getBoundingClientRect();
          if (!r.width || !r.height) continue;
          let p = el, scroller = false;
          while ((p = p.parentElement)) {
            const s = getComputedStyle(p);
            if (['auto', 'scroll', 'hidden'].includes(s.overflowX)) { scroller = true; break; }
          }
          if (!scroller && (r.right > vw + 2 || r.left < -2))
            out.outside.push((el.tagName + ' ' + (el.innerText || '').slice(0, 30)).trim());
        }
        out.outside = out.outside.slice(0, 5);
        return out;
    }"""
    )
    contrast = page.evaluate(CONTRAST)
    return {"keys": keys, "english": english[:5], "contrast": contrast, **layout}


@pytest.fixture(scope="module")
def sweep(browser):
    """Every page in every language, theme and size, as admin: screenshots and checks."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    en, fa = _locale("en"), _locale("fa")
    results = []
    for lang in ("fa", "en"):
        for theme in ("light", "dark"):
            for vp in VIEWPORTS:
                ctx, page, errors = new_page(browser, lang, theme, vp)
                try:
                    login(page, ADMIN, lang)
                    for name, path in PAGES.items():
                        before = len(errors)
                        page.goto(f"{WEB}{path}")
                        page.wait_for_load_state("networkidle")
                        page.wait_for_timeout(400)
                        shot = SHOTS / f"{lang}-{theme}-{vp}-{name}.png"
                        page.screenshot(path=str(shot), full_page=True)
                        checks = _page_checks(page, lang, en, fa)
                        results.append(
                            {
                                "lang": lang,
                                "theme": theme,
                                "vp": vp,
                                "page": name,
                                "errors": errors[before:],
                                **checks,
                            }
                        )
                    logout(page, lang)
                finally:
                    ctx.close()
    (lib.OUT / "ui-sweep.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    return results


@pytest.mark.item(9)
def test_every_page(request, sweep):
    """Every page opens in fa/en, light/dark, desktop/mobile (screenshots)"""
    shots = len(list(SHOTS.glob("*.png")))
    combos = {(r["lang"], r["theme"], r["vp"]) for r in sweep}
    note(
        request,
        f"{len(PAGES)} pages x {len(combos)} combinations, {shots} screenshots; login and sign-out in each",
    )
    assert len(sweep) == len(PAGES) * 8


@pytest.mark.item(11)
def test_console_errors(request, sweep):
    """No errors in the browser console"""
    bad = [
        f"{r['lang']}/{r['theme']}/{r['vp']}/{r['page']}: {e}" for r in sweep for e in r["errors"]
    ]
    # The not-found page is expected to log nothing either.
    note(request, f"{len(bad)} console errors")
    assert not bad, " | ".join(sorted(set(bad))[:8])


@pytest.mark.item(11)
def test_translations(request, sweep):
    """No untranslated text: no raw keys, no English sentences in Persian"""
    bad = []
    for r in sweep:
        if r["keys"]:
            bad.append(f"{r['lang']}/{r['page']}: keys {r['keys'][:3]}")
        if r["english"]:
            bad.append(f"fa/{r['page']}: English {r['english'][:2]}")
    bad = sorted(set(bad))
    note(request, f"{len(bad)} findings")
    assert not bad, " | ".join(bad[:8])


@pytest.mark.item(11)
def test_rtl_layout(request, sweep):
    """Right-to-left in Persian, nothing pushed off screen in either language"""
    bad = []
    for r in sweep:
        where = f"{r['lang']}/{r['vp']}/{r['page']}"
        want = "rtl" if r["lang"] == "fa" else "ltr"
        if r["dir"] != want or r["lang"] != r["lang"]:
            bad.append(f"{where}: dir={r['dir']}")
        if r["overflow"] > 2:
            bad.append(f"{where}: page scrolls sideways by {r['overflow']}px")
        if r["outside"]:
            bad.append(f"{where}: off screen {r['outside'][:2]}")
    bad = sorted(set(bad))
    note(request, f"{len(bad)} findings")
    assert not bad, " | ".join(bad[:8])


@pytest.mark.item(11)
def test_contrast(request, sweep):
    """Text is readable on what is behind it: every page, language, theme and size"""
    bad = sorted(
        {f"{r['theme']}/{r['vp']}/{r['page']}: {t}" for r in sweep for t in r["contrast"]["found"]}
    )
    note(request, f"{sum(r['contrast']['checked'] for r in sweep)} texts, {len(bad)} findings")
    assert all(r["contrast"]["checked"] > 2 for r in sweep)
    assert not bad, " | ".join(bad[:8])


# --------------------------------------------------------------------------- create/edit/delete
@pytest.fixture
def admin_page(browser):
    ctx, page, errors = new_page(browser, "en", "light", "desktop")
    login(page, ADMIN)
    errors.clear()  # before sign-in the app asks /auth/me and gets 401 (expected)
    page.e2e_errors = errors
    yield page
    ctx.close()


def _no_console_errors(request, page: Page):
    """Every create/edit/delete test ends here: no console error since sign-in."""
    errors = page.e2e_errors
    note(request, f"console errors: {len(errors)}")
    assert not errors, "; ".join(errors[:5])


def _dialog(page: Page):
    d = page.get_by_role("dialog")
    expect(d).to_be_visible()
    return d


def _save(page: Page):
    d = page.get_by_role("dialog")
    d.get_by_role("button", name="Save").click()
    expect(d).to_be_hidden(timeout=15000)


def _row(page: Page, text: str):
    return page.get_by_role("row").filter(has_text=text).first


def _delete(page: Page, text: str):
    _row(page, text).get_by_role("button", name="Delete").click()
    _dialog(page).get_by_role("button", name="Delete").click()
    expect(page.get_by_role("dialog")).to_be_hidden(timeout=15000)
    expect(page.get_by_role("row").filter(has_text=text)).to_have_count(0, timeout=10000)


def _edit(page: Page, text: str):
    _row(page, text).get_by_role("button", name="Edit").click()
    return _dialog(page)


@pytest.mark.item(10)
def test_crud_extension(request, admin_page, admin, data):
    """Extensions: edit, delete and create again (1919)"""
    page = admin_page
    page.goto(f"{WEB}/extensions")
    # The list has pages of 25: with the PBX's own extensions, 1919 may not be on the first.
    page.get_by_placeholder("Search by number, name or department").fill("1919")
    # The row opens the panel beside the list; the buttons are there.
    panel = page.get_by_test_id("ext-panel")
    _row(page, "1919").click()
    panel.get_by_role("button", name="Edit").click()
    d = _dialog(page)
    d.get_by_label("Name").fill("E2E 1919 edited")
    _save(page)
    expect(_row(page, "E2E 1919 edited")).to_be_visible()
    panel.get_by_role("button", name="Delete").click()
    _dialog(page).get_by_role("button", name="Delete").click()
    expect(page.get_by_role("dialog")).to_be_hidden(timeout=15000)
    expect(panel).to_be_hidden()
    expect(page.get_by_role("row").filter(has_text="E2E 1919 edited")).to_have_count(0, timeout=10000)
    page.get_by_role("button", name="New extension").click()
    # Step by step: person, extension, phone ("I connect it later"), review.
    form = page.get_by_test_id("form-panel")
    form.get_by_label("Name").fill("E2E 1919")
    form.get_by_role("button", name="Next").click()
    form.get_by_label("Extension number").fill("1919")
    form.get_by_role("button", name="Next").click()
    form.get_by_role("button", name="Next").click()
    form.get_by_role("button", name="Create extension").click()
    expect(form).to_be_hidden(timeout=15000)
    expect(page.get_by_test_id("made")).to_contain_text("1919")
    expect(_row(page, "E2E 1919")).to_be_visible()
    data["passwords"]["1919"] = admin.get("/extensions/1919/secret")["password"]
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_crud_phone(request, admin_page):
    """Phones: create, edit, delete"""
    page = admin_page
    page.goto(f"{WEB}/phones")
    page.get_by_role("button", name="New phone").click()
    d = _dialog(page)
    d.get_by_label("MAC address").fill("00:11:22:E2:E0:01")
    d.get_by_label("Brand").select_option("yealink")
    d.get_by_label("Model").fill("T46U")
    _save(page)
    expect(_row(page, "T46U")).to_be_visible()
    d = _edit(page, "T46U")
    d.get_by_label("Note").fill("E2E edited")
    _save(page)
    expect(_row(page, "E2E edited")).to_be_visible()
    _delete(page, "E2E edited")
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_crud_trunk(request, admin_page):
    """Trunks: create, edit, delete"""
    page = admin_page
    page.goto(f"{WEB}/trunks")
    page.get_by_role("button", name="New trunk").click()
    d = _dialog(page)
    d.get_by_role("radio", name="IP (no registration)").check()
    d.locator("#trunk-name").fill("e2eui")
    d.locator("#trunk-label").fill("E2E UI trunk")
    d.locator("#trunk-host").fill("127.0.0.1")
    d.locator("#trunk-port").fill("5099")
    _save(page)
    expect(_row(page, "E2E UI trunk")).to_be_visible()
    d = _edit(page, "E2E UI trunk")
    d.locator("#trunk-label").fill("E2E UI trunk 2")
    _save(page)
    expect(_row(page, "E2E UI trunk 2")).to_be_visible()
    _delete(page, "E2E UI trunk 2")
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_crud_routes(request, admin_page):
    """Call routes: outbound and inbound route, create, edit, delete"""
    page = admin_page
    page.goto(f"{WEB}/routes")
    page.get_by_role("button", name="New outbound route").click()
    d = _dialog(page)
    d.locator("#route-name").fill("e2euiroute")
    d.locator("#route-label").fill("E2E UI route")
    d.locator("#route-position").fill("9998")
    d.get_by_label("Prefix (removed) 1").fill("7")
    d.get_by_label("Number 1", exact=True).fill("X.")
    add_trunk = d.get_by_role("combobox", name="Add a trunk…")
    if add_trunk.count():  # with a single trunk the dialog has already chosen it
        add_trunk.select_option(lib.TRUNK)
    _save(page)
    expect(_row(page, "E2E UI route")).to_be_visible()
    d = _edit(page, "E2E UI route")
    d.locator("#route-label").fill("E2E UI route 2")
    _save(page)
    _delete(page, "E2E UI route 2")
    page.get_by_role("button", name="New inbound route").click()
    d = _dialog(page)
    d.locator("#inbound-did").fill("02155590009")
    d.locator("#inbound-label").fill("E2E UI inbound")
    d.locator("#inbound-destination").select_option("extension")
    d.locator("#inbound-destination").locator("xpath=following::select[1]").select_option("1901")
    _save(page)
    expect(_row(page, "02155590009")).to_be_visible()
    d = _edit(page, "02155590009")
    d.locator("#inbound-label").fill("E2E UI inbound 2")
    _save(page)
    _delete(page, "02155590009")
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_crud_menu(request, admin_page):
    """Voice menus: create, edit, delete"""
    page = admin_page
    page.goto(f"{WEB}/menus")
    page.get_by_role("button", name="New voice menu").click()
    d = _dialog(page)
    d.locator("#menu-number").fill("2098")
    d.locator("#menu-name").fill("E2E UI menu")
    _save(page)
    expect(_row(page, "E2E UI menu")).to_be_visible()
    d = _edit(page, "E2E UI menu")
    d.locator("#menu-name").fill("E2E UI menu 2")
    _save(page)
    _delete(page, "E2E UI menu 2")
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_crud_ring_group(request, admin_page):
    """Ring groups: create, edit, delete"""
    page = admin_page
    page.goto(f"{WEB}/ring-groups")
    page.get_by_role("button", name="New ring group").click()
    d = _dialog(page)
    d.get_by_label("Number").fill("2197")
    d.get_by_label("Name").fill("E2E UI group")
    _add_member(d, "1911")
    _save(page)
    expect(_row(page, "E2E UI group")).to_be_visible()
    d = _edit(page, "E2E UI group")
    d.get_by_label("Name").fill("E2E UI group 2")
    _save(page)
    _delete(page, "E2E UI group 2")
    _no_console_errors(request, page)


def _add_member(d, number: str):
    box = d.get_by_role("combobox", name=re.compile("Add|member", re.I))
    if box.count():
        box.first.select_option(number)
        add = d.get_by_role("button", name=re.compile("^Add", re.I))
        if add.count():
            add.first.click()
    else:
        d.get_by_role("textbox", name=re.compile("Add|member", re.I)).first.fill(number)
        d.get_by_role("button", name=re.compile("^Add", re.I)).first.click()


@pytest.mark.item(10)
def test_crud_queue(request, admin_page):
    """Call queues: create, edit, delete"""
    page = admin_page
    page.goto(f"{WEB}/queues")
    page.get_by_role("button", name="New queue").click()
    d = _dialog(page)
    d.get_by_label("Number").fill("2298")
    d.get_by_label("Name").fill("E2E UI queue")
    _add_member(d, "1911")
    _save(page)
    expect(_row(page, "E2E UI queue")).to_be_visible()
    d = _edit(page, "E2E UI queue")
    d.get_by_label("Name").fill("E2E UI queue 2")
    _save(page)
    _delete(page, "E2E UI queue 2")
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_crud_hours(request, admin_page):
    """Office hours: create, edit, delete"""
    page = admin_page
    page.goto(f"{WEB}/hours")
    page.get_by_role("button", name="New office hours").click()
    d = _dialog(page)
    d.get_by_label("Name").fill("E2E UI hours")
    _save(page)
    expect(_row(page, "E2E UI hours")).to_be_visible()
    d = _edit(page, "E2E UI hours")
    d.get_by_label("Name").fill("E2E UI hours 2")
    _save(page)
    _delete(page, "E2E UI hours 2")
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_crud_sound(request, admin_page):
    """Sounds: upload, rename, delete"""
    page = admin_page
    wav = lib.WORK / "e2e-ui-sound.wav"
    lib.WORK.mkdir(parents=True, exist_ok=True)
    lib.write_tone(wav, 700, 2, 8000)
    page.goto(f"{WEB}/sounds")
    page.get_by_role("button", name=re.compile("^(Upload|New sound)$")).first.click()
    d = _dialog(page)
    d.get_by_label("Name").fill("E2E UI sound")
    d.get_by_label("Audio file").set_input_files(str(wav))
    d.get_by_role("button", name=re.compile("Save|Upload")).last.click()
    expect(page.get_by_role("dialog")).to_be_hidden(timeout=30000)
    expect(_row(page, "E2E UI sound")).to_be_visible()
    _row(page, "E2E UI sound").get_by_role("button", name=re.compile("Rename|Edit")).click()
    d = _dialog(page)
    d.get_by_label("Name").fill("E2E UI sound 2")
    _save(page)
    _delete(page, "E2E UI sound 2")
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_system_apply(request, admin_page):
    """System: write the configuration and reload Asterisk from the panel"""
    page = admin_page
    page.goto(f"{WEB}/system")
    page.get_by_role("button", name=re.compile("Apply|Write", re.I)).first.click()
    page.wait_for_timeout(3000)
    assert (
        not page.get_by_role("alert").count()
        or "error" not in page.get_by_role("alert").first.inner_text().lower()
    )
    note(
        request,
        "settings on this page (network, retention) were not changed: they are real settings",
    )
    _no_console_errors(request, page)


@pytest.mark.item(10)
def test_operator_read_only(request, browser, operator):
    """Operator: sees every page, but no create/edit/delete, and the API refuses changes"""
    ctx, page, errors = new_page(browser, "en", "light", "desktop")
    found = []
    try:
        login(page, OPERATOR)
        # Before sign-in the app asks /auth/me and gets 401 (expected), as in the sweep.
        errors.clear()
        for name, path in PAGES.items():
            if name in ("not-found",):
                continue
            page.goto(f"{WEB}{path}")
            page.wait_for_load_state("networkidle")
            creates = [v for k, v in _locale("en").items() if re.match(r"\w+\.create$", k)]
            for label in ("Edit", "Delete", "Save", "Upload", "Rename", *creates):
                n = page.get_by_role("button", name=label, exact=True).count()
                if n:
                    found.append(f"{name}: '{label}' x{n}")
        # Signed out, the app asks /auth/me and gets 401 (expected): count errors before that.
        errors = errors[:]
        logout(page)
    finally:
        ctx.close()
    # "refused" collects the write calls the API did NOT refuse with 403.
    refused = []
    for method, path, body in (
        ("POST", "/extensions", {"number": "1919", "display_name": "x"}),
        ("PATCH", "/extensions/1900", {"display_name": "x"}),
        ("DELETE", "/extensions/1900", None),
        ("POST", "/asterisk/apply", None),
        ("GET", "/extensions/1900/secret", None),
    ):
        r = operator.call(method, path, json=body, ok=None)
        if r.status_code != 403:
            refused.append(f"{method} {path}: {r.status_code}")
    note(
        request,
        f"buttons for changes seen: {len(found)}; API write calls refused: {5 - len(refused)}/5; "
        f"console errors: {len(errors)}",
    )
    assert not found, "; ".join(found[:8])
    assert not errors, "; ".join(errors[:5])
    assert not refused, "; ".join(refused)

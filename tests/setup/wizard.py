"""One run through the setup wizard with a real browser (see run.sh)."""

import json
import os
import re
import secrets
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, SUBNET = os.environ["SETUP_URL"], os.environ["SETUP_SUBNET"]
LANGUAGE, SCREEN = os.environ["SETUP_LANGUAGE"], os.environ["SETUP_SCREEN"]
EN = json.loads(Path("/locales/en.json").read_text(encoding="utf-8"))
T = json.loads(Path(f"/locales/{LANGUAGE}.json").read_text(encoding="utf-8"))
VIEWPORT = {
    "desktop": {"width": 1366, "height": 900},
    "mobile": {"width": 390, "height": 844},
}[SCREEN]
PASSWORD = secrets.token_urlsafe(16)
OTHER = "203.0.113.0/24"


def check_page(page, name):
    """Direction, no untranslated text, nothing wider than the screen."""
    page.screenshot(path=f"/out/{LANGUAGE}-{SCREEN}-{name}.png", full_page=True)
    html = page.evaluate(
        "() => ({lang: document.documentElement.lang, dir: document.documentElement.dir,"
        " over: document.documentElement.scrollWidth - window.innerWidth})"
    )
    assert html["lang"] == LANGUAGE and html["dir"] == ("rtl" if LANGUAGE == "fa" else "ltr"), html
    band = page.get_by_test_id("test-installation")  # on every page, also before signing in
    expect(band).to_have_text(T["installation.test"])
    assert html["over"] <= 0, f"{name}: {html['over']} px wider than the screen"
    text = page.locator("main").inner_text()
    keys = [k for k in re.findall(r"\b[a-z]\w+(?:\.\w+)+\b", text) if k in EN]
    assert not keys, f"{name}: keys instead of text: {keys}"
    if LANGUAGE == "fa":
        english = [v for k, v in EN.items() if len(v) > 12 and " " in v and v in text and T[k] != v]
        assert not english, f"{name}: English text: {english}"


def run(page):
    page.goto(URL)  # a new device leads to the wizard by itself
    page.locator("#setup-code").wait_for()
    assert page.url.endswith("/setup"), page.url
    page.locator("#setup-language").select_option(LANGUAGE)
    heading = page.get_by_role("heading", level=1)
    expect(heading).to_have_text(T["setup.title"])
    following = page.get_by_role("button", name=T["common.next"])

    page.locator("#setup-code").fill("AAAA-AAAA")
    following.click()
    expect(page.get_by_role("alert")).to_have_text(T["errors.setup.wrong_code"])
    check_page(page, "1-code")
    page.locator("#setup-code").fill(os.environ["SETUP_CODE"])
    following.click()

    page.get_by_role("button", name=T["setup.restore.title"]).click()
    page.locator("#setup-file").wait_for()
    check_page(page, "2-restore")
    page.get_by_role("button", name=T["setup.back"], exact=True).click()

    # The image of the test has no voice packages: English is there for every panel language.
    expect(page.locator("#setup-voice-language")).to_have_value("en")
    note = page.get_by_text(T["setup.voice.noOwn"])
    expect(note).to_have_count(0 if LANGUAGE == "en" else 1)
    check_page(page, "2-voice")
    following.click()

    page.locator("#setup-password").fill(PASSWORD)
    page.locator("#setup-again").fill(PASSWORD)
    check_page(page, "2-admin")
    following.click()

    management = page.locator("#setup-management")
    expect(management).to_have_value(SUBNET)
    expect(page.get_by_text(T["setup.fixedAddress"])).to_be_visible()
    management.fill(OTHER)  # without the browser's own address
    warning = page.get_by_test_id("setup-lockout")
    expect(warning).to_be_visible()
    check_page(page, "3-networks")
    management.fill(f"{SUBNET}\n{OTHER}")
    expect(warning).to_have_count(0)
    following.click()

    page.locator("#setup-timezone").fill("Asia/Tehran")
    check_page(page, "4-time")
    page.get_by_role("button", name=T["setup.finish"]).click()
    expect(heading).to_have_text(T["setup.doneTitle"])
    check_page(page, "5-done")

    page.get_by_role("link", name=T["login.submit"]).click()
    page.get_by_label(T["login.username"]).fill("admin")
    page.get_by_label(T["login.password"]).fill(PASSWORD)
    page.get_by_role("button", name=T["login.submit"]).click()
    expect(page.get_by_test_id("current-user")).to_have_text("admin")


def main(run=run, name="wizard") -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(
            viewport=VIEWPORT,
            is_mobile=SCREEN == "mobile",
            has_touch=SCREEN == "mobile",
            ignore_https_errors=True,  # nobody trusts the new device's CA yet
        )
        page = context.new_page()
        page.set_default_timeout(15000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            run(page)
            assert not errors, errors
            # Closed now: another browser is sent to the sign-in page, in the chosen language.
            # After a restore that is the language of the backup.
            if name == "wizard":
                other = browser.new_context(ignore_https_errors=True).new_page()
                other.goto(f"{URL}/setup")
                expect(other.get_by_role("heading", level=1)).to_have_text(T["login.title"])
        except Exception as exc:
            page.screenshot(path=f"/out/{LANGUAGE}-{SCREEN}-{name}-failed.png", full_page=True)
            print(f"{name} {LANGUAGE} {SCREEN}: FAILED\n{exc}")
            return 1
    print(f"{name} {LANGUAGE} {SCREEN}: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())

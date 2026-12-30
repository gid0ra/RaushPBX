"""A new device set up from a backup, then a restore in the panel, with a real browser (run.sh)."""

import os
import sys
from pathlib import Path

from playwright.sync_api import expect
from wizard import LANGUAGE, URL, T, check_page, main

PASSPHRASE = "browser test pass phrase"
RESTART = 90_000  # the API starts again at the end


def sign_in(page):
    page.get_by_label(T["login.username"]).fill("admin")
    page.get_by_label(T["login.password"]).fill(os.environ["SETUP_PASSWORD"])
    page.get_by_role("button", name=T["login.submit"]).click()
    expect(page.get_by_test_id("current-user")).to_have_text("admin")


def run(page):
    (file,) = Path("/backup").glob("raushpbx-*")
    page.goto(URL)
    page.locator("#setup-language").select_option(LANGUAGE)
    page.locator("#setup-code").fill(os.environ["SETUP_CODE"])
    page.get_by_role("button", name=T["common.next"]).click()
    page.get_by_role("button", name=T["setup.restore.title"]).click()
    page.locator("#setup-file").set_input_files(file)
    start = page.get_by_role("button", name=T["system.backup.restore.button"], exact=True)
    page.locator("#setup-passphrase").fill("not the pass phrase")
    start.click()
    expect(page.get_by_role("alert")).to_have_text(T["errors.backup.wrong_passphrase"])
    check_page(page, "restore-1-wizard")
    page.locator("#setup-passphrase").fill(PASSPHRASE)
    start.click()
    expect(page.get_by_text(T["setup.restore.done"])).to_be_visible(timeout=RESTART)
    check_page(page, "restore-2-done")
    page.get_by_role("link", name=T["login.submit"]).click()
    sign_in(page)

    page.goto(f"{URL}/system/backups")
    page.get_by_role("button", name=T["system.backup.restore.button"], exact=True).first.click()
    page.locator("#restore-passphrase").fill(PASSPHRASE)
    check_page(page, "restore-3-panel")
    page.get_by_role("button", name=T["system.backup.restore.confirm"]).click()
    expect(page.get_by_text(T["system.backup.restore.running"])).to_be_visible()
    # Signed out at the end, and the same user can sign in again.
    heading = page.get_by_role("heading", level=1)
    expect(heading).to_have_text(T["login.title"], timeout=RESTART)
    sign_in(page)


sys.exit(main(run, "restore"))

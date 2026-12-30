import { QueryClient } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { MENU, menuFor } from "../menu";
import { PAGE_PERMISSION } from "../permissions";
import { ADMIN, ANON, fakeApi, HEALTH, OPERATOR } from "../test/fakeApi";

function open(path: string, user: object) {
  fakeApi({ "GET /auth/me": { status: 200, body: user }, "GET /health": HEALTH });
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

const menu = () => screen.findByRole("navigation", { name: en["nav.main"] });
const names = (root: HTMLElement) => within(root).getAllByRole("link").map((a) => a.textContent);

describe("Side menu", () => {
  beforeEach(async () => {
    localStorage.clear();
    await initI18n();
    await i18n.changeLanguage("en");
  });

  it("leads to every page of the panel, once", () => {
    const pages = MENU.flatMap((g) => g.entries).flatMap((e) => e.pages.map((p) => p.to));
    expect([...pages].sort()).toEqual(Object.keys(PAGE_PERMISSION).sort());
  });

  it("leaves out pages, entries and groups the user may not open", () => {
    const seen = menuFor((page) => page === "/phones" || page === "/calls");
    expect(seen.map((g) => g.label)).toEqual(["nav.group.calls", "nav.group.center"]);
    expect(seen.flatMap((g) => g.entries).map((e) => e.pages.map((p) => p.to))).toEqual([["/calls"], ["/phones"]]);
  });

  it("follows the list of permissions, not the name of the role", async () => {
    open("/calls", { ...ADMIN, permissions: ["reports.view", "phones.view", "something.new"] });
    expect(names(await menu())).toEqual([en["nav.reports"], en["nav.extensionsPhones"]]);
    const phones = screen.getByRole("link", { name: en["nav.extensionsPhones"] });
    expect(phones).toHaveAttribute("href", "/phones");
  });

  it("links to the source of this version, signed in or not (AGPL)", async () => {
    open("/calls", OPERATOR);
    await menu();
    const href = expect.stringMatching(/^https:\/\/github\.com\/gid0ra\/RaushPBX\/tree\/./);
    expect(screen.getByRole("link", { name: en["nav.source"] })).toHaveAttribute("href", href);
    expect(screen.getByRole("link", { name: en["nav.licenses"] })).toHaveAttribute("href", "/licenses.txt");
    cleanup();
    fakeApi({ "GET /auth/me": ANON, "GET /setup": { status: 200, body: { needed: false, language: null } } });
    window.history.pushState({}, "", "/login");
    render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
    expect(await screen.findByRole("link", { name: en["nav.source"] })).toHaveAttribute("href", href);
  });

  it("marks the entry of the page and switches pages of one entry with tabs", async () => {
    open("/phones", OPERATOR);
    const entry = within(await menu()).getByRole("link", { name: en["nav.extensionsPhones"] });
    expect(entry).toHaveAttribute("aria-current", "page");
    const tabs = screen.getByRole("navigation", { name: en["nav.extensionsPhones"] });
    expect(names(tabs)).toEqual([en["nav.extensions"], en["nav.phones"]]);
    expect(within(tabs).getByRole("link", { name: en["nav.phones"] })).toHaveAttribute("aria-current", "page");
    await userEvent.click(within(tabs).getByRole("link", { name: en["nav.extensions"] }));
    expect(window.location.pathname).toBe("/extensions");
    expect(entry).toHaveAttribute("aria-current", "page");
  });

  it("on small screens opens with a button and closes with Escape or a choice", async () => {
    open("/", OPERATOR);
    await menu();
    const button = screen.getByRole("button", { name: en["nav.open"] });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: en["nav.close"] })).toHaveFocus();
    expect(screen.getByRole("main", { hidden: true }).closest("[inert]")).not.toBeNull();
    await userEvent.keyboard("{Escape}");
    expect(button).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(button);
    await userEvent.click(within(await menu()).getByRole("link", { name: en["nav.voicemail"] }));
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(window.location.pathname).toBe("/voicemail");
  });
});

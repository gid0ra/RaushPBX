import { QueryClient } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import fa from "../../locales/fa.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { MENU, menuFor } from "../menu";
import { PAGE_PERMISSION } from "../permissions";
import { ADMIN, ANON, fakeApi, HEALTH, OPERATOR } from "../test/fakeApi";

function open(path: string, user: object) {
  fakeApi({ "GET /auth/me": { status: 200, body: user }, "GET /health": HEALTH });
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

const menu = () => screen.findByRole("navigation", { name: en["nav.main"] });
const names = (root: HTMLElement) => within(root).getAllByRole("link").map((a) => a.getAttribute("aria-label") ?? a.textContent);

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
    await userEvent.click(await screen.findByTestId("current-user"));
    await userEvent.click(screen.getByRole("button", { name: en["about.title"] }));
    const about = screen.getByRole("dialog", { name: en["about.title"] });
    expect(about).toHaveTextContent(__VERSION__);
    const href = expect.stringMatching(/^https:\/\/github\.com\/gid0ra\/RaushPBX\/tree\/./);
    expect(within(about).getByRole("link", { name: en["about.source"] })).toHaveAttribute("href", href);
    expect(within(about).getByRole("link", { name: en["about.licenses"] })).toHaveAttribute("href", "/licenses.txt");
    expect(within(about).getByRole("link", { name: en["about.guide"] })).toHaveAttribute(
      "href",
      `${__SOURCE_URL__}/docs/admin-guide.md`,
    );
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: /User menu/ })).toHaveFocus();
    cleanup();
    fakeApi({ "GET /auth/me": ANON, "GET /setup": { status: 200, body: { needed: false, language: null } } });
    window.history.pushState({}, "", "/login");
    render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
    expect(await screen.findByRole("link", { name: en["nav.source"] })).toHaveAttribute("href", href);
  });

  it("has a user menu that works with the keyboard and closes with Escape or a click outside", async () => {
    open("/", OPERATOR);
    const button = await screen.findByRole("button", { name: /User menu/ });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: en["auth.logout"] })).toBeNull();
    button.focus();
    await userEvent.keyboard("{Enter}");
    expect(button).toHaveAttribute("aria-expanded", "true");
    await userEvent.tab();
    expect(screen.getByRole("radio", { name: en["theme.light"] })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("radio", { name: en["language.en"] })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: en["password.title"] })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: en["about.title"] })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: en["auth.logout"] })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(button).toHaveFocus();
    await userEvent.click(button);
    await userEvent.click(screen.getByRole("main"));
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("on a small screen Escape closes the user menu first, then the side menu", async () => {
    open("/", OPERATOR);
    await menu();
    const side = screen.getByRole("button", { name: en["nav.open"] });
    await userEvent.click(side);
    await userEvent.click(screen.getByTestId("current-user"));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("button", { name: en["auth.logout"] })).toBeNull();
    expect(side).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{Escape}");
    expect(side).toHaveAttribute("aria-expanded", "false");
    expect(side).toHaveFocus();
  });

  it("offers up to three languages side by side, more as a list", () => {
    const some = (n: number) => ["en", "fa", "de", "fr"].slice(0, n).map((code) => ({ code }));
    const { rerender } = render(<LanguageSwitcher languages={some(3)} />);
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    rerender(<LanguageSwitcher languages={some(4)} />);
    expect(screen.getByRole("combobox", { name: en["language.label"] })).toBeInTheDocument();
    expect(screen.queryByRole("radio")).toBeNull();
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

  it("on small screens shows every page under its entry", async () => {
    open("/phones", ADMIN);
    await menu();
    await userEvent.click(screen.getByRole("button", { name: en["nav.open"] }));
    const links = within(await menu()).getAllByRole("link");
    const pages = MENU.flatMap((g) => g.entries).flatMap((e) => e.pages.map((p) => p.to));
    expect(links.map((a) => a.getAttribute("href"))).toEqual(pages);
    expect(links.filter((a) => a.hasAttribute("aria-current")).map((a) => a.getAttribute("href"))).toEqual(["/phones"]);
    await userEvent.click(within(await menu()).getByRole("link", { name: en["nav.ringGroups"] }));
    expect(window.location.pathname).toBe("/ring-groups");
    expect(screen.getByRole("button", { name: en["nav.open"] })).toHaveAttribute("aria-expanded", "false");
  });

  it("has a short name under each icon that is a part of the whole name", () => {
    for (const words of [en, fa] as Record<string, string>[])
      for (const entry of MENU.flatMap((g) => g.entries))
        expect(words[entry.label].toLowerCase()).toContain(words[entry.short ?? entry.label].toLowerCase());
  });

  it("switches the theme with the button at the top, the same choice as in the user menu", async () => {
    open("/voicemail", OPERATOR);
    await userEvent.click(await screen.findByRole("button", { name: en["theme.toDark"] }));
    expect(document.documentElement).toHaveClass("dark");
    await userEvent.click(screen.getByTestId("current-user"));
    expect(screen.getByRole("radio", { name: en["theme.dark"] })).toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: en["theme.light"] }));
    expect(screen.getByRole("button", { name: en["theme.toDark"] })).toBeInTheDocument();
    expect(document.documentElement).not.toHaveClass("dark");
  });

  it("has exactly one title on every page", async () => {
    for (const path of Object.keys(PAGE_PERMISSION)) {
      open(path, ADMIN);
      expect(await screen.findAllByRole("heading", { level: 1 }), path).toHaveLength(1);
      cleanup();
    }
  });
});

import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../locales/en.json";
import type { Update } from "../api/update";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi } from "../test/fakeApi";
import { page } from "./UpdateSettings";

const IDLE: Update = {
  version: "0.8.0",
  unavailable: null,
  running: false,
  state: null,
  target: null,
  error: null,
  detail: null,
  checked: 1_800_000_000,
  check_error: null,
  latest: { version: "0.8.1", notes: "Better calls" },
  auto_check: true,
  active_calls: 0,
};

/** The page over a server whose answer the test can change (null: the panel is away). */
async function open(data: Partial<Update>) {
  const server: { now: Update | null } = { now: { ...IDLE, ...data } };
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: ADMIN },
    "GET /update": () => (server.now ? { status: 200, body: server.now } : { status: 502, body: {} }),
    "POST /update/install": () => {
      server.now = { ...IDLE, running: true };
      return { status: 202, body: null };
    },
    "POST /update/check": { status: 202, body: null },
    "POST /update/auto": { status: 204 },
  });
  window.history.pushState({}, "", "/system/update");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  return { server, calls, card: within(await screen.findByTestId("update")) };
}

describe("Update page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("shows the notes and installs only after a confirmation that warns about calls", async () => {
    const { card, calls } = await open({ active_calls: 2 });
    expect(card.getByText("Better calls")).toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: en["system.update.install"] }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("alert")).toHaveTextContent("2 calls are active now");
    expect(calls).not.toContain("POST /update/install");
    await userEvent.click(dialog.getByRole("button", { name: en["system.update.installAnyway"] }));
    expect(await card.findByText(en["system.update.waiting"])).toBeInTheDocument();
    expect(calls).toContain("POST /update/install");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("follows the update through the restart and then loads the new page", async () => {
    const reload = vi.spyOn(page, "reload").mockImplementation(() => {});
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { server, card } = await open({ running: true, state: "switch", target: "0.8.1" });
    expect(card.getByText(en["system.update.step.switch"])).toBeInTheDocument();
    server.now = null;
    await act(() => vi.advanceTimersByTimeAsync(3100));
    expect(await card.findByText(en["system.update.away"])).toBeInTheDocument();
    server.now = { ...IDLE, version: "0.8.1", running: true, state: "check", target: "0.8.1", latest: null };
    await act(() => vi.advanceTimersByTimeAsync(3100));
    expect(await card.findByText(en["system.update.step.check"])).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();
    server.now = { ...server.now, running: false, state: "done" };
    await act(() => vi.advanceTimersByTimeAsync(3100));
    await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  });

  it("gives the reason after a rollback", async () => {
    const { card } = await open({
      state: "rolled_back",
      target: "0.8.1",
      error: "check_failed",
      detail: "rpbx_web: unhealthy",
    });
    expect(card.getByRole("alert")).toHaveTextContent("Version 0.8.1 did not work");
    expect(card.getByRole("alert")).toHaveTextContent(en["system.update.reason.check_failed"]);
    expect(card.getByText("rpbx_web: unhealthy")).toBeInTheDocument();
  });

  it("says why updates are not available", async () => {
    const { card } = await open({ unavailable: "managed_by_git", latest: null });
    expect(card.getByText(en["system.update.unavailable.managed_by_git"])).toBeInTheDocument();
    expect(card.queryByRole("button")).toBeNull();
  });

  it("looks for releases every day only after a yes, and reminds to do it by hand", async () => {
    const { server, calls, card } = await open({ auto_check: null, latest: null });
    expect(card.getByText(en["system.update.auto.unasked"])).toBeInTheDocument();
    expect(card.getByTestId("update-by-hand")).toBeInTheDocument();
    server.now = { ...IDLE, latest: null };
    await userEvent.click(card.getByRole("button", { name: en["system.update.auto.turnOn"] }));
    expect(await card.findByText(en["system.update.auto.on"])).toBeInTheDocument();
    expect(calls).toContain("POST /update/auto");
    expect(card.queryByTestId("update-by-hand")).toBeNull();
  });

  it.each([{ auto_check: false }, { auto_check: null, unavailable: "managed_by_git" }])(
    "the dashboard reminds as well: %o",
    async (data) => {
      const { card } = await open({ ...data, latest: null });
      expect(card.getByTestId("update-by-hand")).toBeInTheDocument();
      await userEvent.click(screen.getAllByRole("link", { name: en["nav.dashboard"] })[0]);
      expect(await screen.findByTestId("update-by-hand")).toHaveTextContent(en["dashboard.updateByHand"]);
    },
  );

  it("tells the admin on the dashboard", async () => {
    await open({});
    await userEvent.click(screen.getAllByRole("link", { name: en["nav.dashboard"] })[0]);
    expect(await screen.findByTestId("update-notice")).toHaveTextContent("0.8.1");
  });
});

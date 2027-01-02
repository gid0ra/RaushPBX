import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { emptyFilters, filterParams, formatSeconds } from "../../api/callRecords";
import { formatTime, pbxToday, setPbxZone } from "../../format";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, HEALTH, OPERATOR } from "../../test/fakeApi";

const CALLS = [
  {
    id: 7,
    start: "2026-12-22T10:00:00Z",
    answer: "2026-12-22T10:00:05Z",
    end: "2026-12-22T10:01:05Z",
    duration: 65,
    talk: 65,
    direction: "outbound",
    from_number: "1001",
    to_number: "09121234567",
    extension: "1001",
    trunk: "main",
    result: "answered",
    records: 2,
    menus: [],
  },
  {
    id: 8,
    start: "2026-12-22T11:00:00Z",
    answer: null,
    end: "2026-12-22T11:00:20Z",
    duration: 20,
    talk: 0,
    direction: "inbound",
    from_number: "09123334444",
    to_number: "02155550000",
    extension: "1002",
    trunk: "main",
    result: "no-answer",
    records: 1,
    menus: [
      { number: "2000", keys: ["1"] },
      { number: "2009", keys: ["9", "-"] },
    ],
  },
  {
    // A ring group: two phones rung, no trunk.
    id: 9,
    start: "2026-12-22T10:00:00Z",
    answer: "2026-12-22T10:00:04Z",
    end: "2026-12-22T10:00:30Z",
    duration: 30,
    talk: 26,
    direction: "internal",
    from_number: "1001",
    to_number: "2100",
    extension: "1001",
    trunk: "",
    result: "answered",
    records: 2,
    menus: [],
    scores: [{ queue: "2200", member: "1001", score: 4 }],
    redirects: [
      { extension: "1003", to: "1001" },
      { extension: "1004", to: "voicemail" },
      { extension: "1005", to: "announcement" },
    ],
  },
];

function backend(user = OPERATOR) {
  const urls: URL[] = [];
  let retention = 365;
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: user },
    "GET /health": HEALTH,
    "GET /trunks": { status: 200, body: [{ name: "main", label: "Main provider" }] },
    "GET /menus": { status: 200, body: [{ number: "2000", name: "Main menu" }] },
    "GET /cdr": (_init, url) => {
      urls.push(url);
      const direction = url.searchParams.get("direction");
      const menu = url.searchParams.get("menu");
      const items = CALLS.filter(
        (c) => (!direction || c.direction === direction) && (!menu || c.menus.some((m) => m.number === menu)),
      );
      return { status: 200, body: { items, total: items.length, page: 1, page_size: 50 } };
    },
    "GET /cdr/summary": {
      status: 200,
      body: { total: 2, answered: 1, inbound: 1, outbound: 1, internal: 0, inbound_missed: 1, unknown: 0, service: 3 },
    },
    "GET /status": {
      status: 200,
      body: {
        asterisk: { state: "up", version: "24.0.0", started_at: null, last_reload_at: null },
        extensions: { total: 0, enabled: 0, online: 0 },
      },
    },
    "GET /settings/network": { status: 200, body: { public_address: null } },
    "GET /settings/call-records": () => ({ status: 200, body: { retention_days: retention } }),
    "PUT /settings/call-records": (init) => {
      retention = JSON.parse(String(init?.body)).retention_days;
      return { status: 200, body: { retention_days: retention } };
    },
  });
  return { calls, urls, retention: () => retention };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("call record helpers", () => {
  it("sends days; the server knows when they start at the PBX", () => {
    const f = { ...emptyFilters("2026-12-22"), number: "+98912", direction: "inbound" as const };
    const q = filterParams(f);
    expect(q.get("first_day")).toBe("2026-12-22");
    expect(q.get("last_day")).toBe("2026-12-22");
    expect(q.get("number")).toBe("+98912");
    expect(q.get("direction")).toBe("inbound");
    expect(q.has("extension")).toBe(false);
  });

  it("shows times and today in the time zone of the PBX, not of the browser", () => {
    const late = "2026-12-22T21:00:00Z";
    setPbxZone("Asia/Tehran");
    expect(pbxToday(new Date(late))).toBe("2026-12-23");
    expect(formatTime(late, "en", { timeStyle: "short", hourCycle: "h23" })).toBe("00:30");
    setPbxZone("America/New_York");
    expect(pbxToday(new Date(late))).toBe("2026-12-22");
    expect(formatTime(late, "en", { timeStyle: "short", hourCycle: "h23" })).toBe("16:00");
  });

  it("formats talk time", () => {
    expect(formatSeconds(5)).toBe("0:05");
    expect(formatSeconds(65)).toBe("1:05");
    expect(formatSeconds(3725)).toBe("1:02:05");
  });
});

describe("Call records page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("lists today's calls for an operator, with a CSV link for the same filter", async () => {
    const api = backend();
    renderAt("/calls");
    const row = await screen.findByTestId("call-7");
    expect(within(row).getByText(en["calls.direction.outbound"])).toBeInTheDocument();
    expect(within(row).getByText("09121234567")).toBeInTheDocument();
    expect(within(row).getByText("Main provider")).toBeInTheDocument();
    expect(within(row).getByText(en["calls.result.answered"])).toBeInTheDocument();
    expect(within(row).getByText("1:05")).toBeInTheDocument();
    expect(within(row).getByText("2 attempts (trunks tried)")).toBeInTheDocument();
    expect(within(screen.getByTestId("call-8")).getByText(en["calls.result.no-answer"])).toBeInTheDocument();
    // Two phones rung for an internal call: attempts, but no word about trunks.
    expect(within(screen.getByTestId("call-9")).getByText("2 attempts")).toBeInTheDocument();
    expect(within(screen.getByTestId("call-9")).getByText("Score 4 of 5")).toBeInTheDocument();
    expect(screen.getByTestId("call-9")).toHaveTextContent("Redirected from 1003 to 1001");
    expect(screen.getByTestId("call-9")).toHaveTextContent("Redirected from 1004 to its voicemail");
    expect(screen.getByTestId("call-9")).toHaveTextContent("Not allowed to call 1005: heard a message");
    expect(screen.getByTestId("cdr-summary")).toHaveTextContent("2 calls: 1 answered");
    expect(screen.getByTestId("cdr-summary")).toHaveTextContent("3 to the PBX itself");
    // The menu path: names where the menu still exists, keys, then the extension reached.
    await waitFor(() =>
      expect(screen.getByTestId("call-8-menus")).toHaveTextContent("Main menu (1) → 2009 (9, no key) → 1002"),
    );
    expect(screen.getByTestId("call-7-menus")).toHaveTextContent("–");

    const today = pbxToday();
    expect(api.urls[0].searchParams.get("first_day")).toBe(today);
    expect(api.urls[0].searchParams.get("last_day")).toBe(today);
    expect(screen.getByRole("button", { name: en["calls.export"] })).toBeEnabled();
    expect(screen.getByText(en["calls.refreshNote"])).toBeInTheDocument();
    expect(screen.getByRole("search")).toHaveTextContent("Asia/Tehran");
    // The menu has the page; operators cannot change anything here.
    expect(screen.getByRole("link", { name: en["nav.reports"] })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en["common.save"] })).not.toBeInTheDocument();
  });

  it("does not ask again and again for a long period", async () => {
    backend();
    renderAt("/calls?from=2026-01-01&to=2026-12-31");
    await screen.findByTestId("call-7");
    expect(screen.getByText(en["calls.noRefresh"])).toBeInTheDocument();
    expect(screen.queryByText(en["calls.refreshNote"])).not.toBeInTheDocument();
  });

  it("filters, and does not ask the server with an invalid filter", async () => {
    const api = backend();
    renderAt("/calls");
    await screen.findByTestId("call-7");

    await userEvent.selectOptions(screen.getByLabelText(en["calls.filter.direction"]), "inbound");
    await waitFor(() => expect(screen.queryByTestId("call-7")).not.toBeInTheDocument());
    expect(screen.getByTestId("call-8")).toBeInTheDocument();
    expect(api.urls.at(-1)?.searchParams.get("direction")).toBe("inbound");

    await userEvent.selectOptions(screen.getByLabelText(en["calls.filter.direction"]), "");
    await userEvent.selectOptions(await screen.findByLabelText(en["calls.filter.menu"]), "2000");
    await waitFor(() => expect(api.urls.at(-1)?.searchParams.get("menu")).toBe("2000"));
    expect(api.urls.at(-1)?.searchParams.has("direction")).toBe(false);
    await waitFor(() => expect(screen.queryByTestId("call-7")).not.toBeInTheDocument());

    const asked = api.urls.length;
    await userEvent.type(screen.getByLabelText(en["calls.filter.extension"]), "12a");
    expect(await screen.findByText(en["calls.filter.extensionInvalid"])).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 400));
    expect(api.urls.slice(asked).some((u) => u.searchParams.has("extension"))).toBe(false);
  });

  it("lets an admin change how long records are kept", async () => {
    const api = backend(ADMIN);
    renderAt("/system/calls");
    const input = await screen.findByLabelText(en["system.calls.retention"]);
    expect(input).toHaveValue("365");
    await userEvent.clear(input);
    await userEvent.type(input, "10");
    const form = input.closest("form") as HTMLFormElement;
    await userEvent.click(within(form).getByRole("button", { name: en["common.save"] }));
    expect(screen.getByText(en["system.calls.invalid"])).toBeInTheDocument();
    expect(api.calls).not.toContain("PUT /settings/call-records");
    await userEvent.clear(input);
    await userEvent.type(input, "730");
    await userEvent.click(within(form).getByRole("button", { name: en["common.save"] }));
    expect(await within(form).findByText(en["system.calls.saved"])).toBeInTheDocument();
    expect(api.retention()).toBe(730);
  });
});

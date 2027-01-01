import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi, HEALTH, OPERATOR } from "../test/fakeApi";
import { hoursToShow, scale } from "./dashboard/HoursChart";
import { splitUptime } from "./dashboard/ServerPanel";

const contact = { ip: "192.168.1.50", port: 5060, user_agent: "Zoiper 5", status: "Reachable", rtt_ms: 3.42, expires_at: null };

const QUEUE = {
  number: "2200",
  name: "Support",
  strategy: "ringall",
  waiting: 2,
  longest_wait_seconds: 75,
  completed: 7,
  abandoned: 1,
  avg_hold_seconds: 12,
  avg_talk_seconds: 95,
  members: [
    { number: "1001", display_name: "Reception", state: "available", calls_taken: 4, last_call_at: null },
    { number: "1002", display_name: "Sales", state: "in_call", calls_taken: 3, last_call_at: null },
  ],
  callers: [],
};

const party = (number: string, name: string | null = null) => ({ number, name });
const CALLS = [
  { id: "1", direction: "inbound", state: "talking", caller: party("09120000001"), other: party("1002", "Sales"), ringing: [], place: { kind: "queue", number: "2200", name: "Support" }, trunk: "Main provider", seconds: 3725 },
  { id: "2", direction: "internal", state: "ringing", caller: party("1001", "Reception"), other: null, ringing: [party("1002", "Sales"), party("1003")], place: null, trunk: null, seconds: 8 },
];
const TODAY = {
  day: "2026-12-22", timezone: "Asia/Tehran", hour: 11, total: 9, answered: 5, inbound: 6, outbound: 2, internal: 1, inbound_missed: 2, unknown: 1, service: 3,
  hours: [
    { hour: 9, total: 4, answered: 4, inbound_missed: 0 },
    { hour: 10, total: 5, answered: 1, inbound_missed: 2 },
  ],
};
/** What the dashboard takes from a report of one day. */
const report = (day: string, since: string, hours: [number, number, number][]) => ({
  first: day, last: day, calls_since: since, queues_since: since, target: 20,
  hours: hours.map(([hour, inbound, outbound]) => ({ weekday: 2, hour, total: inbound + outbound, inbound, outbound })),
  queue_totals: { answered: 50, in_target: 43 },
});
const CALL = {
  id: 7, start: "2026-12-22T07:30:00Z", answer: null, end: null, duration: 80, talk: 75, direction: "inbound",
  from_number: "09120000001", to_number: "2200", extension: "1002", trunk: "main", result: "answered", records: 1, menus: [],
};
const GB = 1024 ** 3;
const SERVER = {
  cpu_percent: 12.4, cpu_count: 8, memory: { total: 32 * GB, used: 8 * GB },
  disk: { total: 200 * GB, used: 100 * GB, free: 100 * GB, percent: 50, level: "ok" },
};

type Options = {
  up?: boolean;
  registered?: boolean;
  deskPhone?: boolean;
  queues?: boolean;
  admin?: boolean;
  server?: object;
  trunk?: string;
  /** When the first call was stored. */
  since?: string;
  noReports?: boolean;
  today?: object;
};

function me({ admin, noReports }: Options) {
  const user = admin ? ADMIN : OPERATOR;
  return noReports ? { ...user, permissions: user.permissions.filter((p) => p !== "reports.view") } : user;
}

function api(opts: Options) {
  const { up = true } = opts;
  const state = { registered: opts.registered ?? true };
  fakeApi({
    "GET /auth/me": { status: 200, body: me(opts) },
    "GET /health": HEALTH,
    "GET /reports/calls": (_init, url) => {
      const day = new URL(String(url), "http://pbx").searchParams.get("from")!;
      const since = opts.since ?? "2026-12-01T00:00:00Z";
      const hours: [number, number, number][] =
        day === TODAY.day ? [[9, 3, 1], [10, 4, 0]] : [[9, 2, 1], [10, 2, 2], [11, 50, 0], [12, 9, 9]];
      return { status: 200, body: report(day, since, hours) };
    },
    "GET /cdr": { status: 200, body: { items: [CALL], total: 1, page: 1, page_size: 6 } },
    "GET /status/calls": { status: 200, body: { asterisk_state: up ? "up" : "down", items: up ? CALLS : [] } },
    "GET /status/today": { status: 200, body: { ...TODAY, ...opts.today } },
    "GET /status/server": { status: 200, body: { ...SERVER, ...opts.server } },
    "GET /status": () => ({
      status: 200,
      body: {
        asterisk: up
          ? { state: "up", version: "24.0.0", started_at: null, uptime_seconds: 90061 }
          : { state: "down", error: "x", version: null, started_at: null, uptime_seconds: null },
        extensions: { total: 3, enabled: 2, online: up ? (state.registered ? 1 : 0) : null },
        checked_at: "2026-12-22T00:00:00Z",
      },
    }),
    "GET /status/trunks": () => ({
      status: 200,
      body: {
        asterisk_state: up ? "up" : "down",
        error: null,
        checked_at: "2026-12-22T00:00:00Z",
        items: up
          ? [{ name: "main", label: "Main provider", type: "registration", enabled: true, state: opts.trunk ?? "registered", registration: "Registered", rtt_ms: null }]
          : [],
      },
    }),
    "GET /status/queues": () => ({
      status: 200,
      body: { asterisk_state: up ? "up" : "down", error: null, checked_at: "2026-12-22T00:00:00Z", items: opts.queues ? [QUEUE] : [] },
    }),
    "GET /status/extensions": () => ({
      status: 200,
      body: {
        asterisk_state: up ? "up" : "down",
        error: null,
        checked_at: "2026-12-22T00:00:00Z",
        items: [
          { number: "1001", display_name: "Reception", enabled: true, state: state.registered ? "online" : "offline", has_phone: false, contacts: state.registered ? [contact] : [] },
          { number: "1002", display_name: "Sales", enabled: true, state: "offline", has_phone: opts.deskPhone ?? false, contacts: [] },
          { number: "1003", display_name: "Old", enabled: false, state: "disabled", has_phone: true, contacts: [] },
        ],
      },
    }),
  });
  return state;
}

function renderHome() {
  window.history.pushState({}, "", "/");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Dashboard", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("shows Asterisk, counts and only registered phones (operator can see it)", async () => {
    api({});
    renderHome();
    const card = await screen.findByTestId("card-asterisk");
    await waitFor(() => expect(card).toHaveTextContent(en["system.state.up"]));
    expect(card).toHaveTextContent("24.0.0");
    expect(card).toHaveTextContent("Up for 1 d 1 h 1 min");
    expect(screen.getByTestId("card-extensions")).toHaveTextContent("1 of 2 online");
    expect(screen.getByTestId("card-extensions")).toHaveTextContent("1002 is offline");
    const row = await screen.findByTestId("reg-1001");
    expect(row).toHaveTextContent("192.168.1.50:5060");
    expect(row).toHaveTextContent("Zoiper 5");
    expect(row).toHaveTextContent("3.4 ms");
    expect(within(screen.getByTestId("registered")).queryByText("Sales")).not.toBeInTheDocument();
    const trunk = await screen.findByTestId("trunk-status-main");
    expect(trunk).toHaveTextContent("Main provider");
    expect(trunk).toHaveTextContent(en["trunks.state.registered"]);
  });

  it("shows call queues with waiting callers and members", async () => {
    api({ queues: true });
    renderHome();
    const queue = await screen.findByTestId("queue-status-2200");
    expect(queue).toHaveTextContent("Support (2200)");
    expect(queue).toHaveTextContent("2 callers waiting");
    expect(queue).toHaveTextContent("longest 1:15");
    expect(queue).toHaveTextContent("7 answered, 1 gave up");
    expect(screen.getByTestId("queue-member-2200-1001")).toHaveTextContent(en["queues.member.available"]);
    expect(screen.getByTestId("queue-member-2200-1002")).toHaveTextContent(en["queues.member.in_call"]);
  });

  it("shows calls in progress and what waits", async () => {
    api({ queues: true });
    renderHome();
    const [talking, ringing] = await screen.findAllByTestId("live-call");
    expect(talking).toHaveTextContent("09120000001");
    expect(talking).toHaveTextContent("1002 Sales");
    expect(talking).toHaveTextContent("Queue Support");
    expect(talking).toHaveTextContent("1:02:05");
    expect(ringing).toHaveTextContent("1002 Sales, 1003");
    expect(ringing).toHaveTextContent(en["dashboard.live.state.ringing"]);
    expect(screen.getByTestId("card-talking")).toHaveTextContent("11 outside, 0 internal");
    await waitFor(() => expect(screen.getByTestId("card-waiting")).toHaveTextContent("2 waiting in queues · longest 1:15"));
  });

  it("shows the calls of today, also as a table", async () => {
    api({});
    renderHome();
    await waitFor(() => expect(screen.getByTestId("card-calls")).toHaveTextContent("Calls today9"));
    expect(screen.getByTestId("card-answered")).toHaveTextContent("Answered556% of all calls");
    expect(screen.getByTestId("card-missed")).toHaveTextContent("Missed2");
    // The parts add up to all calls. Of one call nobody knows who answered, so it does not say "answered".
    const mix = within(screen.getByTestId("mix")).getAllByRole("listitem").map((li) => li.textContent);
    expect(mix).toEqual(["Incoming, not missed444%", "Outgoing222%", "Internal111%", "Missed incoming222%"]);
    expect(screen.getByTestId("mix")).toHaveTextContent("Without 3 calls to the PBX itself");
    const cells = () => within(screen.getByTestId("hour-10")).getAllByRole("cell").map((c) => c.textContent);
    await waitFor(() => expect(cells()).toEqual(["4", "0", "1", "2"]));
  });

  it("compares with the same full hours of yesterday", async () => {
    api({});
    renderHome();
    // It is 11 something: 9 and 10 of both days, and not the 50 calls of yesterday after 11.
    await waitFor(() => expect(screen.getByTestId("card-calls")).toHaveTextContent("Until 11:00: 9, yesterday 7"));
  });

  it("does not compare when yesterday was not stored from the start", async () => {
    api({ since: "2026-12-21T09:00:00Z" });
    renderHome();
    await screen.findByTestId("recent-call");
    await waitFor(() => expect(screen.getByTestId("hour-10").textContent).toBe("104012"));
    expect(screen.getByTestId("card-calls")).not.toHaveTextContent("yesterday");
  });

  it("shows nothing from the reports without the right to see them", async () => {
    api({ noReports: true, queues: true });
    renderHome();
    await waitFor(() => expect(screen.getByTestId("card-calls")).toHaveTextContent("Calls today9"));
    await screen.findByTestId("queue-status-2200");
    expect(within(screen.getByTestId("card-calls")).queryByRole("link")).not.toBeInTheDocument();
    for (const id of ["recent-calls", "in-target"]) expect(screen.queryByTestId(id)).not.toBeInTheDocument();
    // Still a chart: all calls and the missed ones.
    expect(screen.getByTestId("hour-10").textContent).toBe("10521");
  });

  it("shows the last calls with the name of the extension", async () => {
    api({});
    renderHome();
    const row = await screen.findByTestId("recent-call");
    await waitFor(() => expect(row).toHaveTextContent("1002 Sales"));
    expect(row).toHaveTextContent("1:15");
    expect(row).toHaveTextContent(en["calls.result.answered"]);
  });

  it("shows who is free in a queue and the share answered in time", async () => {
    api({ queues: true });
    renderHome();
    expect(await screen.findByTestId("queue-status-2200")).toHaveTextContent("1 of 2 members free");
    expect(await screen.findByTestId("in-target")).toHaveTextContent("Answered under 20 s today86%");
  });

  it("says so when there was no call yet", async () => {
    api({ today: { hour: 0, total: 0, answered: 0, inbound: 0, outbound: 0, internal: 0, inbound_missed: 0, unknown: 0, service: 0, hours: [] } });
    renderHome();
    await waitFor(() => expect(screen.getByTestId("mix")).toHaveTextContent(en["dashboard.hours.none"]));
    expect(screen.getByTestId("card-calls")).not.toHaveTextContent("yesterday");
    expect(screen.getByTestId("card-answered")).not.toHaveTextContent("%");
  });

  it("shows processor, memory and disk, and unknown values as unknown", async () => {
    api({ server: { cpu_percent: null } });
    renderHome();
    await waitFor(() => expect(screen.getByTestId("server-memory")).toHaveTextContent("25%8 of 32 GB used"));
    expect(screen.getByTestId("server-disk")).toHaveTextContent("50%100 GB free of 200 GB");
    expect(screen.getByTestId("server-cpu")).toHaveTextContent(en["common.unknown"]);
    expect(screen.getByTestId("server-cpu")).not.toHaveTextContent("%");
  });

  it("says that all is well only when everything is known", async () => {
    api({});
    renderHome();
    expect(await screen.findByText(en["dashboard.allWell"])).toBeInTheDocument();
  });

  it("does not say so while the disk is not known", async () => {
    api({ server: { disk: null } });
    renderHome();
    await screen.findByTestId("reg-1001");
    expect(await screen.findByText(en["dashboard.notAllKnown"])).toBeInTheDocument();
    expect(screen.queryByText(en["dashboard.allWell"])).not.toBeInTheDocument();
  });

  it("lists what needs attention, the most serious first", async () => {
    const disk = { total: 200 * GB, used: 184 * GB, free: 16 * GB, percent: 92, level: "critical" };
    api({ queues: true, server: { disk }, trunk: "not_registered" });
    renderHome();
    const item = await screen.findByTestId("disk");
    expect(item).toHaveTextContent("Serious: The data disk is 92% full");
    const trunk = await screen.findByTestId("trunk-main");
    expect(trunk).toHaveTextContent("Trunk Main provider is not working");
    expect(within(trunk).getByRole("link")).toHaveAttribute("href", "/trunks");
    // a member of the queue is free: the queue is not a problem
    expect(screen.queryByTestId("queue-2200")).not.toBeInTheDocument();
    const list = within(screen.getByTestId("attention")).getAllByRole("listitem");
    expect(list[0]).toBe(item);
  });

  it("names offline extensions that have a phone, but not disabled ones", async () => {
    api({ deskPhone: true });
    renderHome();
    const item = await screen.findByTestId("phones-offline");
    expect(item).toHaveTextContent("The phone of 1 extension is offline");
    expect(item).toHaveTextContent("1002 (Sales).");
    expect(screen.queryByText(en["dashboard.allWell"])).not.toBeInTheDocument();
  });

  it("does not call it all well for an admin while the backup state is not known", async () => {
    api({ admin: true });
    renderHome();
    await screen.findByTestId("reg-1001");
    expect(await screen.findByText(en["dashboard.notAllKnown"])).toBeInTheDocument();
  });

  it("hides the queue section without queues", async () => {
    api({});
    renderHome();
    await screen.findByTestId("reg-1001");
    expect(screen.queryByTestId("queues")).not.toBeInTheDocument();
  });

  it("shows when Asterisk is down and nothing is registered", async () => {
    api({ up: false, registered: false });
    renderHome();
    const card = await screen.findByTestId("card-asterisk");
    await waitFor(() => expect(card).toHaveTextContent(en["system.state.down"]));
    expect(await screen.findByTestId("asterisk")).toHaveTextContent(en["dashboard.asteriskDown"]);
    for (const id of ["card-talking", "card-waiting", "card-extensions"])
      expect(screen.getByTestId(id)).toHaveTextContent("–");
    expect(await screen.findByText(en["dashboard.noneRegistered"])).toBeInTheDocument();
  });

  it("follows a phone going away on the next refresh", async () => {
    const state = api({});
    renderHome();
    await screen.findByTestId("reg-1001");
    state.registered = false;
    await waitFor(() => expect(screen.queryByTestId("reg-1001")).not.toBeInTheDocument(), { timeout: 7000 });
    expect(screen.getByText(en["dashboard.noneRegistered"])).toBeInTheDocument();
  }, 10_000);
});

describe("splitUptime", () => {
  it("splits seconds", () => {
    expect(splitUptime(0)).toEqual({ d: 0, h: 0, m: 0 });
    expect(splitUptime(90061)).toEqual({ d: 1, h: 1, m: 1 });
    expect(splitUptime(-5)).toEqual({ d: 0, h: 0, m: 0 });
  });
});

describe("hoursToShow", () => {
  it("shows the working hours, and more when there were calls", () => {
    expect(hoursToShow([]).map((h) => h.hour)).toEqual([8, 9, 10, 11, 12, 13, 14, 15, 16, 17]);
    const hours = hoursToShow([{ hour: 6, total: 1, answered: 1, inbound_missed: 0 }, { hour: 20, total: 2, answered: 0, inbound_missed: 2 }]);
    expect([hours[0], hours.at(-1)?.hour, hours.length]).toEqual([{ hour: 6, total: 1, answered: 1, inbound_missed: 0 }, 20, 15]);
  });
});

describe("scale of the chart", () => {
  it.each([
    [1, [0, 1]],
    [3, [0, 1, 2, 3]],
    [24, [0, 10, 20, 30]],
    [180, [0, 50, 100, 150, 200]],
    [1200, [0, 500, 1000, 1500]],
  ])("up to %i", (most, marks) => expect(scale(most)).toEqual(marks));
});

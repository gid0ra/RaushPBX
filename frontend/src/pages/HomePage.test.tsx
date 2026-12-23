import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { fakeApi, HEALTH, OPERATOR } from "../test/fakeApi";
import { splitUptime } from "./HomePage";

const contact = { ip: "172.30.20.50", port: 5060, user_agent: "Zoiper 5", status: "Reachable", rtt_ms: 3.42, expires_at: null };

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

function api(opts: { up?: boolean; registered?: boolean; queues?: boolean }) {
  const { up = true } = opts;
  const state = { registered: opts.registered ?? true };
  fakeApi({
    "GET /auth/me": { status: 200, body: OPERATOR },
    "GET /health": HEALTH,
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
          ? [{ name: "main", label: "Main provider", type: "registration", enabled: true, state: "registered", registration: "Registered", rtt_ms: null }]
          : [],
      },
    }),
    "GET /status/queues": () => ({
      status: 200,
      body: { asterisk_state: "up", error: null, checked_at: "2026-12-22T00:00:00Z", items: opts.queues ? [QUEUE] : [] },
    }),
    "GET /status/extensions": () => ({
      status: 200,
      body: {
        asterisk_state: up ? "up" : "down",
        error: null,
        checked_at: "2026-12-22T00:00:00Z",
        items: [
          { number: "1001", display_name: "Reception", enabled: true, state: state.registered ? "online" : "offline", contacts: state.registered ? [contact] : [] },
          { number: "1002", display_name: "Sales", enabled: true, state: "offline", contacts: [] },
          { number: "1003", display_name: "Old", enabled: false, state: "disabled", contacts: [] },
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
    expect(screen.getByTestId("card-extensions")).toHaveTextContent("1 of 2");
    const row = await screen.findByTestId("reg-1001");
    expect(row).toHaveTextContent("172.30.20.50:5060");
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

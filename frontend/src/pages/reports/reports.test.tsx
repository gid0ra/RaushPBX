import { QueryClient } from "@tanstack/react-query";
import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { App } from "../../App";
import { pbxToday, setPbxZone } from "../../format";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, HEALTH, OPERATOR } from "../../test/fakeApi";
import { useNumbers } from "./numbers";
import { buckets, coverage, dayCount, periodBefore, presetRange } from "./period";

const COUNTS = {
  total: 0, answered: 0, inbound: 0, outbound: 0, internal: 0, inbound_missed: 0,
  unknown: 0, service: 0, inbound_answered: 0, outbound_answered: 0,
};
const QUEUE = {
  entered: 10, answered: 8, abandoned: 1, left: 1, unfinished: 0, refused: 2,
  in_target: 6, wait_average: 14, wait_longest: 75,
};

function report(first: string, last: string, since: { calls: string | null; queues: string | null }) {
  const now = first === "2026-12-21";
  return {
    first,
    last,
    totals: { ...COUNTS, total: 20, inbound: 16, inbound_answered: now ? 12 : 8, inbound_missed: now ? 4 : 8, outbound: 4 },
    days: [
      { ...COUNTS, date: first },
      { ...COUNTS, date: last, inbound: 16, inbound_answered: 12, inbound_missed: 4 },
    ],
    hours: [{ ...COUNTS, weekday: 1, hour: 10, inbound: 16, inbound_answered: 12, inbound_missed: 4 }],
    extensions: [{ number: "1001", name: "Sara", made: 4, made_answered: 3, received: 5, missed: 2, talk: 3900 }],
    lost: { queue: 2, menu: 1, ring: 1, voicemail: 0, refused: 0 },
    queue_totals: QUEUE,
    queues: [
      { ...QUEUE, number: "2200", name: "Sales" },
      { ...QUEUE, number: "2201", name: "Support" },
    ],
    target: 20,
    calls_since: since.calls,
    queues_since: since.queues,
  };
}

function trends(queue: string, first: string, since: { calls: string | null; queues: string | null }) {
  const day = (n: number) => new Date(Date.parse(first) + n * 86_400_000).toISOString().slice(0, 10);
  const member = { not_picked_up: 1, talk_average: 90, ring_average: 6 };
  return {
    queue,
    queues: [{ number: "2200", name: "Sales" }],
    target: 20,
    calls_since: since.calls,
    queues_since: since.queues,
    hours: [{ weekday: 1, hour: 10, count: 6 }],
    weekdays: { 1: 4, 2: 4, 3: 4, 4: 4, 5: 4, 6: 4, 7: 0 },
    lengths: [
      { start: 0, end: 60, count: 5 },
      { start: 60, end: 180, count: first === "2026-12-21" ? 7 : 4 },
      { start: 600, end: null, count: 0 },
    ],
    days: [
      { date: day(0), answered: 20, in_target: 15 },
      { date: day(1), answered: 20, in_target: 10 },
      { date: day(2), answered: 2, in_target: 0 },
      { date: day(3), answered: 0, in_target: 0 },
    ],
    answered: 42,
    members: [
      { ...member, number: "1001", name: "Sara", answered: 10 },
      { ...member, number: "1002", name: "Ali", answered: 32, ring_average: null },
    ],
  };
}

function rates(scale: string, since: string | null) {
  return {
    scale,
    since,
    spans: [
      { first: "2026-12-14", last: "2026-12-20", answered: 0, total: 0, finished: true },
      { first: "2026-12-21", last: "2026-12-27", answered: 12, total: 16, finished: false },
    ],
  };
}

function backend(
  user = OPERATOR,
  since: { calls: string | null; queues: string | null } = { calls: "2026-01-01T00:00:00Z", queues: "2026-01-01T00:00:00Z" },
  asked = 20,
) {
  const saved: unknown[] = [];
  const ok = (body: unknown) => ({ status: 200, body });
  const calls = fakeApi({
    "GET /auth/me": ok(user),
    "GET /health": HEALTH,
    "GET /reports/calls": (_i, url) => ok(report(url.searchParams.get("from")!, url.searchParams.get("to")!, since)),
    "GET /reports/queues/2200": ok({
      number: "2200",
      name: "Sales",
      target: 20,
      queues_since: since.queues,
      totals: QUEUE,
      hours: [{ ...QUEUE, hour: 10 }],
      waits: [
        { start: 0, end: 10, answered: 5, abandoned: 0, left: 0 },
        { start: 60, end: null, answered: 3, abandoned: 1, left: 1 },
      ],
      members: [{ number: "1001", name: "Sara", answered: 8, not_picked_up: 3, talk: 800 }],
    }),
    "GET /reports/extensions/1001": ok({
      number: "1001", name: "Sara", calls_since: since.calls, made: 4, made_answered: 3, received: 5, missed: 2,
      not_taken: 3, talk: 3900, talk_average: 487,
      results: [{ direction: "outbound", result: "busy", count: 4 }],
      sources: [{ number: "2200", name: "Sales", count: 4 }, { number: "", name: "", count: 1 }],
      days: [{ date: "2026-12-21", made: 4, received: 5, talk: 3900 }],
    }),
    "GET /reports/trends": (_i, url) => ok(trends(url.searchParams.get("queue")!, url.searchParams.get("from")!, since)),
    "GET /reports/rates": (_i, url) => ok(rates(url.searchParams.get("scale")!, since.calls)),
    "GET /reports/survey": (_i, url) => ok(survey(url.searchParams.get("queue")!, url.searchParams.get("scale")!, asked)),
    "PUT /reports/survey/scores/71": (init) => {
      saved.push(JSON.parse(String(init?.body)).done);
      return ok({ done_at: "2026-12-27T09:00:00Z", done_by: "admin" });
    },
    "PUT /settings/reports": (init) => {
      saved.push(JSON.parse(String(init?.body)).answer_target);
      return ok({ answer_target: saved.at(-1) });
    },
    "GET /cdr": ok({ items: [], total: 0, page: 1, page_size: 50 }),
    "GET /cdr/summary": ok(COUNTS),
    "GET /extensions": ok([]),
    "GET /trunks": ok([]),
  });
  return { calls, saved };
}

function survey(queue: string, scale: string, asked = 20) {
  const low = { member: "1002", member_name: "Ali", queue: "2200", queue_name: "Sales", start: "2026-12-22T09:00:00Z" };
  return {
    queue, scale, asked, since: asked ? "2026-12-15T08:00:00Z" : null,
    scored: 15, average: 4.2, transferred: 3, off: 0,
    scores: [[5, 8], [4, 4], [3, 1], [2, 1], [1, 1]].map(([score, count]) => ({ score, count })),
    members: [
      { number: "1002", name: "Ali", asked: 6, scored: 3, average: 2 },
      { number: "1001", name: "Sara", asked: 14, scored: 12, average: 4.75 },
    ],
    low_total: 2, low_done: 1,
    low: [
      { ...low, event_id: 71, score: 1, caller: "02155550001", done_at: null, done_by: null },
      { ...low, event_id: 72, score: 2, caller: "02155550002", done_at: "2026-12-23T09:00:00Z", done_by: "sara" },
    ],
    spans: [
      { first: "2026-12-07", last: "2026-12-13", asked: 0, scored: 0, average: null, finished: true },
      { first: "2026-12-14", last: "2026-12-20", asked: 4, scored: 0, average: null, finished: true },
      { first: "2026-12-21", last: "2026-12-27", asked, scored: 15, average: 4.2, finished: true },
    ],
  };
}

function open(path: string) {
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

const WEEK = "from=2026-12-21&to=2026-12-27";
/** Where a number leads, without the period. */
function filterOf(link: HTMLElement) {
  const url = new URL(link.getAttribute("href")!, "http://localhost");
  expect(url.pathname).toBe("/calls");
  expect(url.searchParams.get("counted")).toBe("true");
  return Object.fromEntries([...url.searchParams].filter(([k]) => !["from", "to", "counted"].includes(k)));
}

describe("Period of a report", () => {
  it("shows the months of a long period in charts", () => {
    const days = (from: string, n: number) =>
      Array.from({ length: n }, (_, i) => ({
        date: new Date(Date.parse(from) + i * 86_400_000).toISOString().slice(0, 10),
      }));
    expect(buckets(days("2026-01-01", 92), "en")).toHaveLength(92);
    const months = buckets(days("2026-01-15", 100), "en");
    expect(months.map((b) => [b.from, b.to, b.days.length])).toEqual([
      ["2026-01-15", "2026-01-31", 17],
      ["2026-02-01", "2026-02-28", 28],
      ["2026-03-01", "2026-03-31", 31],
      ["2026-04-01", "2026-04-24", 24],
    ]);
    // 21 March 2026 = 1 Farvardin 1405.
    expect(buckets(days("2026-03-20", 100), "fa").map((b) => b.from)).toEqual([
      "2026-03-20", "2026-03-21", "2026-04-21", "2026-05-22", "2026-06-22",
    ]);
  });

  it("knows the months of the language", () => {
    // 29 December 2026 = 8 Dey 1405.
    expect(presetRange("month", "en", "2026-12-29")).toEqual({ from: "2026-12-01", to: "2026-12-29" });
    expect(presetRange("month", "fa", "2026-12-29")).toEqual({ from: "2026-12-22", to: "2026-12-29" });
    expect(presetRange("lastMonth", "en", "2026-01-15")).toEqual({ from: "2025-12-01", to: "2025-12-31" });
    expect(presetRange("lastMonth", "fa", "2026-12-29")).toEqual({ from: "2026-11-22", to: "2026-12-21" });
    expect(presetRange("week", "fa", "2026-12-29")).toEqual({ from: "2026-12-23", to: "2026-12-29" });
  });

  it("compares with as many days right before", () => {
    const week = { from: "2026-12-21", to: "2026-12-27" };
    expect(periodBefore(week)).toEqual({ from: "2026-12-14", to: "2026-12-20" });
    expect(dayCount(periodBefore(week))).toBe(7);
  });

  it("tells what is stored, by the day at the PBX", () => {
    setPbxZone("Asia/Tehran");
    const week = { from: "2026-12-21", to: "2026-12-27" };
    expect(coverage(week, "2026-12-20T21:00:00Z")).toBe("all");
    expect(coverage(week, "2026-12-21T21:00:00Z")).toBe("part");
    expect(coverage(week, "2026-12-27T21:00:00Z")).toBe("none");
    expect(coverage(week, null)).toBe("none");
  });
});

describe("Numbers of a report", () => {
  it("shows less than a minute in seconds", async () => {
    await initI18n();
    await act(() => i18n.changeLanguage("en"));
    const { result } = renderHook(() => useNumbers());
    expect([0, 45, 60, 3599, 3900].map(result.current.hours)).toEqual(["0 s", "45 s", "1 min", "59 min", "1 h 5 min"]);
  });
});

describe("Sales manager's report", () => {
  beforeEach(async () => {
    await initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("compares with the period before, and every number leads to its calls", async () => {
    backend();
    open(`/reports?${WEEK}`);
    const rate = await screen.findByTestId("kpi-rate");
    expect(rate).toHaveTextContent("75%");
    await waitFor(() => expect(rate).toHaveTextContent(/before: .?50%/));
    const link = (id: string) => within(screen.getByTestId(id)).getAllByRole("link");
    expect(filterOf(link("kpi-inbound")[0])).toEqual({ direction: "inbound" });
    expect(filterOf(link("kpi-missed")[0])).toEqual({ lost: "any" });
    expect(filterOf(link("kpi-target")[0])).toEqual({ queue: "any", queue_result: "answered", wait_to: "20" });
    // The places add up to the missed calls.
    expect(link("lost").map((a) => Number(a.textContent)).reduce((a, b) => a + b)).toBe(4);
    expect(filterOf(link("share-menu")[0])).toEqual({ lost: "menu" });
    expect(filterOf(link("queue-2200")[4])).toEqual({ queue: "2200", queue_result: "left" });
    expect(screen.getByTestId("queue-any")).toHaveTextContent("8 (80%)");
  });

  it("asks for the Excel file of the period shown", async () => {
    const calls = backend().calls;
    open(`/reports?${WEEK}`);
    await userEvent.click(await screen.findByRole("button", { name: en["reports.excel"] }));
    expect(calls).toContain(`GET /reports/calls.xlsx?${WEEK}&lang=en`);
  });

  it("says no data, not 0, where nothing is stored", async () => {
    backend(OPERATOR, { calls: "2026-12-23T08:00:00Z", queues: null });
    open(`/reports?${WEEK}`);
    const wait = await screen.findByTestId("kpi-wait");
    expect(wait).toHaveTextContent(en["reports.noData"]);
    expect(screen.getByTestId("queues")).toHaveTextContent(en["reports.noData"]);
    expect(screen.getByTestId("kpi-inbound")).toHaveTextContent("16");
    // Said once, not under every number.
    expect(screen.getByTestId("compared")).toHaveTextContent(/^Nothing to compare with/);
    expect(screen.queryByText(/^before:/)).not.toBeInTheDocument();
    expect(screen.getByText(/stored since December 23, 2026/)).toBeInTheDocument();
    expect(screen.getByTestId("row-2026-12-21")).toHaveTextContent(en["reports.noData"]);
    expect(screen.getByTestId("row-2026-12-27")).not.toHaveTextContent(en["reports.noData"]);
  });

  it("keeps the period when the tab changes, and starts with the last 7 days", async () => {
    const { calls } = backend();
    open("/reports");
    await screen.findByTestId("kpi-rate");
    expect(calls.some((c) => c.startsWith("GET /reports/calls?") && c.endsWith(`to=${pbxToday()}`))).toBe(true);
    await userEvent.selectOptions(screen.getByLabelText(en["reports.preset"]), "yesterday");
    const day = presetRange("yesterday", "en").from;
    await waitFor(() => expect(window.location.search).toBe(`?from=${day}&to=${day}`));
    await userEvent.click(screen.getByRole("link", { name: en["nav.reportHours"] }));
    expect(window.location.pathname + window.location.search).toBe(`/reports/hours?from=${day}&to=${day}`);
  });

  it("shows one queue with its members; only admins set the target", async () => {
    const { saved } = backend(ADMIN);
    open(`/reports/queues?${WEEK}&n=2200`);
    const member = await screen.findByTestId("member-1001");
    expect(member).toHaveTextContent("Sara (1001)");
    expect(member).toHaveTextContent("1:40");
    const links = within(member).getAllByRole("link");
    expect(filterOf(links[0])).toEqual({ queue: "2200", member: "1001" });
    expect(filterOf(links[1])).toEqual({ queue: "2200", member: "1001", member_result: "not-picked-up" });
    const long = within(screen.getByTestId("row-w60")).getAllByRole("link");
    expect(filterOf(long[1])).toEqual({ queue: "2200", queue_result: "abandoned", wait_from: "60" });

    const input = screen.getByLabelText(en["reports.target"]);
    await userEvent.clear(input);
    await userEvent.type(input, "3");
    expect(screen.getByText(en["errors.report.invalid_target"])).toBeInTheDocument();
    await userEvent.type(input, "0");
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(saved).toEqual([30]));
  });

  it("does not offer the target to operators", async () => {
    backend(OPERATOR);
    open(`/reports/queues?${WEEK}`);
    await screen.findByTestId("queue-2200");
    expect(screen.queryByLabelText(en["reports.target"])).not.toBeInTheDocument();
  });

  it("shows one extension: where calls came from and how its own calls ended", async () => {
    backend();
    open(`/reports/extensions?${WEEK}&n=1001`);
    expect(await screen.findByTestId("kpi-talk")).toHaveTextContent("1 h 5 min");
    // Also the name of the PDF file.
    const title = screen.getByRole("heading", { level: 1 }).textContent!;
    expect(title).toMatch(/^Extension 1001 – ./);
    expect(document.title).toBe(`${title} December 21, 2026 to December 27, 2026`);
    // A bar is as long as the share beside it.
    const share = screen.getByTestId("share-direct");
    const [bar] = share.querySelectorAll<HTMLElement>("[style]");
    expect(share).toHaveTextContent(`(${Math.round(parseFloat(bar.style.width))}%)`);
    const link = (id: string) => filterOf(within(screen.getByTestId(id)).getByRole("link"));
    expect(link("share-2200")).toEqual({ extension: "1001", role: "received", via: "2200" });
    expect(link("share-direct")).toEqual({ extension: "1001", role: "received", via: "direct" });
    expect(link("share-busy")).toEqual({ extension: "1001", role: "made", direction: "outbound", result: "busy" });
    expect(link("kpi-not-taken")).toEqual({ extension: "1001", role: "not-taken" });
  });

  it("shows the week with links, for the chosen kind of call", async () => {
    backend();
    open(`/reports/hours?${WEEK}`);
    const cell = await screen.findByTestId("cell-1-10");
    expect(cell).toHaveTextContent("16");
    await userEvent.selectOptions(screen.getByLabelText(en["reports.measure"]), "inbound_missed");
    expect(cell).toHaveTextContent("4");
    expect(filterOf(within(cell).getByRole("link"))).toEqual({ lost: "any", weekday: "1", hour: "10" });
  });

  it("shows trends with the calls of each number, and names a weak day only with enough calls", async () => {
    backend();
    open(`/reports/trends?from=2026-12-01&to=2026-12-28`);
    const cell = await screen.findByTestId("cell-1-10");
    expect(cell).toHaveTextContent("1.5"); // 6 calls on 4 Mondays
    expect(filterOf(within(cell).getByRole("link"))).toEqual({ direction: "inbound", weekday: "1", hour: "10" });
    expect(screen.getByTestId("cell-7-10")).toHaveTextContent("–"); // no Sunday with data
    expect(screen.getByTestId("busy-hours")).toHaveTextContent(en["reports.busyAverage"]);
    expect(filterOf(within(screen.getByTestId("row-l60")).getByRole("link"))).toEqual({
      direction: "inbound", result: "answered", talk_from: "60", talk_to: "180",
    });
    // The day with 2 calls had 0%, but that says little.
    expect(screen.getByTestId("weakest")).toHaveTextContent("Wednesday, December 2 (50%)");
    const day = within(screen.getByTestId("row-2026-12-02"));
    expect(day.getAllByRole("link").map(filterOf)).toEqual([
      { queue: "any", queue_result: "answered", wait_to: "20" },
      { queue: "any", queue_result: "answered" },
    ]);
  });

  it("shows the answer rate by week or month, and marks what is not complete", async () => {
    const { calls } = backend();
    open(`/reports/trends?${WEEK}`);
    const week = await screen.findByTestId("row-2026-12-21");
    const rate = within(screen.getByTestId("answer-rate"));
    expect(within(rate.getByTestId("row-2026-12-21")).getAllByRole("link").map(filterOf)).toEqual([
      { direction: "inbound", result: "answered" },
      { lost: "any" },
    ]);
    expect(week).toBeInTheDocument();
    expect(rate.getByTestId("row-2026-12-21")).toHaveTextContent("December 27, 2026*124" + "75%");
    expect(rate.getByText(en["reports.openNote"])).toBeInTheDocument();
    await userEvent.click(rate.getByRole("radio", { name: en["reports.scale.months"] }));
    await waitFor(() => expect(calls).toContain("GET /reports/rates?to=2026-12-27&scale=months&lang=en&queue="));
    await waitFor(() => expect(rate.getByRole("heading")).toHaveTextContent(en["reports.rateMonths"]));
  });

  it("compares the members by name first, and sorts by a heading", async () => {
    backend();
    open(`/reports/trends?${WEEK}&n=2200`);
    await screen.findByTestId("member-1001");
    const panel = within(screen.getByTestId("members"));
    const order = () => panel.getAllByRole("row").slice(1).map((r) => r.dataset.testid);
    expect(order()).toEqual(["member-1002", "member-1001"]); // Ali, Sara
    await userEvent.click(panel.getByRole("button", { name: new RegExp(en["reports.ringAverage"]) }));
    expect(order()).toEqual(["member-1001", "member-1002"]);
    expect(panel.getByRole("columnheader", { name: new RegExp(en["reports.ringAverage"]) })).toHaveAttribute(
      "aria-sort", "descending",
    );
    expect(screen.getByTestId("member-1001")).toHaveTextContent("10 (24%)");
    expect(filterOf(within(screen.getByTestId("member-1001")).getAllByRole("link")[0])).toEqual({
      queue: "2200", member: "1001",
    });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Trends and satisfaction – queue Sales (2200)");
    await waitFor(() => expect(screen.getByTestId("lengths")).toHaveTextContent(/12 answered calls · before: .?9/));
  });

  it("shows the scores of the survey, and every number leads to its calls", async () => {
    const { calls } = backend();
    open(`/reports/trends?${WEEK}&n=2200`);
    expect(await screen.findByTestId("survey-average")).toHaveTextContent("4.2 of 5");
    const base = screen.getByTestId("survey-base");
    expect(base).toHaveTextContent("15 scores from 20 answered calls (75%)");
    const queue = { queue: "2200" };
    expect(within(base).getAllByRole("link").map(filterOf)).toEqual([
      { ...queue, survey: "scored" }, { ...queue, survey: "asked" },
    ]);
    expect(filterOf(within(screen.getByTestId("share-score5")).getByRole("link"))).toEqual({ ...queue, survey: "5" });
    expect(filterOf(within(screen.getByTestId("survey-apart")).getByRole("link"))).toEqual({ ...queue, survey: "transferred" });
    // Few scores: the average says that it is too early.
    expect(screen.getByTestId("survey-member-1002")).toHaveTextContent(`2.0 · ${en["reports.survey.few"]}`);
    expect(screen.getByTestId("survey-member-1001")).toHaveTextContent("Sara (1001)4.8121486%");
    expect(within(screen.getByTestId("survey-member-1001")).getAllByRole("link").map(filterOf)).toEqual([
      { ...queue, member: "1001", survey: "scored" }, { ...queue, member: "1001", survey: "asked" },
    ]);
    const trend = within(screen.getByTestId("survey-trend"));
    expect(trend.getByTestId("row-2026-12-07")).toHaveTextContent(en["reports.noData"]); // before the survey
    expect(trend.getByTestId("row-2026-12-14")).toHaveTextContent("04–"); // no score is not 0
    expect(trend.getByTestId("row-2026-12-21")).toHaveTextContent("15204.2");
    await userEvent.click(trend.getByRole("radio", { name: en["reports.scale.months"] }));
    await waitFor(() => expect(calls).toContain(`GET /reports/survey?${WEEK}&scale=months&lang=en&queue=2200`));
  });

  it("marks a low score as followed up", async () => {
    const { calls, saved } = backend(ADMIN);
    open(`/reports/trends?${WEEK}`);
    const low = within(await screen.findByTestId("low-71"));
    expect(filterOf(low.getByRole("link"))).toEqual({ queue: "any", score_id: "71" });
    expect(screen.getByTestId("low-count")).toHaveTextContent("2 low scores, 1 followed up");
    expect(screen.getByTestId("low-72")).toHaveTextContent("sara");
    const loads = () => calls.filter((c) => c.startsWith("GET /reports/survey?")).length;
    const before = loads();
    await userEvent.click(low.getByRole("button"));
    await waitFor(() => expect(saved).toEqual([true]));
    await waitFor(() => expect(loads()).toBe(before + 1)); // shows what others marked, too
  });

  it("operators see who followed up, and cannot mark", async () => {
    backend(OPERATOR);
    open(`/reports/trends?${WEEK}`);
    expect(await screen.findByTestId("low-71")).toHaveTextContent(en["reports.survey.low.open"]);
    expect(within(screen.getByTestId("survey-low")).queryByRole("button")).not.toBeInTheDocument();
  });

  it("says once that there was no survey, without zeros", async () => {
    backend(ADMIN, undefined, 0);
    open(`/reports/trends?${WEEK}`);
    expect(await screen.findByText(en["reports.survey.none"])).toBeInTheDocument();
    for (const id of ["survey-trend", "survey-members", "survey-low"])
      expect(screen.queryByTestId(id)).not.toBeInTheDocument();
    expect(screen.getByTestId("survey")).not.toHaveTextContent(/\d/);
  });

  it("the trends say no data where nothing is stored", async () => {
    backend(OPERATOR, { calls: "2026-12-29T08:00:00Z", queues: null });
    open(`/reports/trends?${WEEK}`);
    for (const id of ["busy-hours", "lengths", "answer-rate", "in-target", "members"])
      expect(await screen.findByTestId(id)).toHaveTextContent(en["reports.noData"]);
  });

  it("the call list takes the filters of the link, names them and can drop them", async () => {
    const { calls } = backend();
    open(`/calls?${WEEK}&counted=true&queue=2200&queue_result=abandoned&wait_from=60&nonsense=1`);
    const only = await screen.findByTestId("calls-only");
    expect(only).toHaveTextContent("in queue 2200, hung up while waiting, waited 60 seconds or more");
    const list = calls.find((c) => c.startsWith("GET /cdr?"))!;
    for (const part of ["first_day=2026-12-21", "last_day=2026-12-27", "queue=2200", "wait_from=60", "counted=true"])
      expect(list).toContain(part);
    expect(list).not.toContain("nonsense");
    await userEvent.click(within(only).getByRole("button", { name: en["calls.only.remove"] }));
    await waitFor(() => expect(window.location.search).toBe(`?${WEEK}`));
    expect(screen.queryByTestId("calls-only")).not.toBeInTheDocument();
  });

  it("opens the tables and uses the light theme on paper", async () => {
    backend();
    open(`/reports?${WEEK}`);
    const table = (await screen.findByTestId("by-day")).querySelector("details")!;
    document.documentElement.classList.add("dark");
    window.dispatchEvent(new Event("beforeprint"));
    expect(table.open).toBe(true);
    expect(document.documentElement).not.toHaveClass("dark");
    window.dispatchEvent(new Event("afterprint"));
    expect(table.open).toBe(false);
    expect(document.documentElement).toHaveClass("dark");
    document.documentElement.classList.remove("dark");
  });
});

import { useSearchParams } from "react-router";

import type { Range } from "../../api/reports";
import { pbxToday } from "../../format";
import { addDays, addMonths, fromShamsi, toShamsi } from "../../shamsi";

export const PRESETS = ["today", "yesterday", "week", "days30", "month", "lastMonth"] as const;
export type Preset = (typeof PRESETS)[number];

const DAY = /^\d{4}-\d{2}-\d{2}$/;
export const MAX_DAYS = 366;

/** First day of the month `back` months ago: a Shamsi month in Persian. */
function monthStart(today: string, back: number, language: string): string {
  const shamsi = language === "fa" ? toShamsi(today) : null;
  if (shamsi) return fromShamsi(addMonths({ ...shamsi, day: 1 }, -back)) ?? today;
  const [year, month] = today.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1 - back, 1)).toISOString().slice(0, 10);
}

export function presetRange(preset: Preset, language: string, today = pbxToday()): Range {
  switch (preset) {
    case "today":
      return { from: today, to: today };
    case "yesterday":
      return { from: addDays(today, -1), to: addDays(today, -1) };
    case "week":
      return { from: addDays(today, -6), to: today };
    case "days30":
      return { from: addDays(today, -29), to: today };
    case "month":
      return { from: monthStart(today, 0, language), to: today };
    case "lastMonth":
      return { from: monthStart(today, 1, language), to: addDays(monthStart(today, 0, language), -1) };
  }
}

export const dayCount = (r: Range) => Math.round((Date.parse(r.to) - Date.parse(r.from)) / 86_400_000) + 1;

/** A chart of more days than this shows months. */
const DAY_BARS = 92;

export type Bucket<T> = Range & { month: boolean; days: T[] };

/** The bars of a chart: each day, or the months of a long period (Shamsi months in Persian). */
export function buckets<T extends { date: string }>(days: T[], language: string): Bucket<T>[] {
  if (days.length <= DAY_BARS) return days.map((d) => ({ from: d.date, to: d.date, month: false, days: [d] }));
  const all: Bucket<T>[] = [];
  let start = "";
  for (const d of days) {
    const its = monthStart(d.date, 0, language);
    if (its !== start) all.push({ from: d.date, to: d.date, month: true, days: [] });
    start = its;
    const bucket = all[all.length - 1];
    bucket.to = d.date;
    bucket.days.push(d);
  }
  return all;
}

/** As many days, right before. */
export function periodBefore(r: Range): Range {
  return { from: addDays(r.from, -dayCount(r)), to: addDays(r.from, -1) };
}

export type PeriodState = {
  range: Range;
  before: Range;
  setRange: (r: Range) => void;
  /** The queue or extension the page is about, or empty. */
  number: string;
  setNumber: (n: string) => void;
};

/** The period is in the address, so the tabs, a reload and a sent link keep it. */
export function usePeriod(): PeriodState {
  const [params, setParams] = useSearchParams();
  const [from, to] = [params.get("from") ?? "", params.get("to") ?? ""];
  const good = DAY.test(from) && DAY.test(to) && !Number.isNaN(Date.parse(from)) && !Number.isNaN(Date.parse(to));
  const range = good && from <= to && dayCount({ from, to }) <= MAX_DAYS ? { from, to } : presetRange("week", "en");
  const number = params.get("n") ?? "";
  const put = (values: Record<string, string>) =>
    setParams((old) => {
      const next = new URLSearchParams(old);
      for (const [k, v] of Object.entries(values)) if (v) next.set(k, v);
      else next.delete(k);
      return next;
    });
  return {
    range,
    before: periodBefore(range),
    setRange: (r) => put(r),
    number: /^\d{1,8}$/.test(number) ? number : "",
    setNumber: (n) => put({ n }),
  };
}

/** What is stored about a period: all of it, only its later days, or nothing. */
export function coverage(r: Range, since: string | null): "all" | "part" | "none" {
  if (!since) return "none";
  const first = pbxToday(new Date(since));
  return first <= r.from ? "all" : first <= r.to ? "part" : "none";
}

/** The call list with exactly the calls a number of the report counts. */
export function callsLink(r: Range, filter: Record<string, string | number> = {}): string {
  const q = new URLSearchParams({ from: r.from, to: r.to, counted: "true" });
  for (const [k, v] of Object.entries(filter)) q.set(k, String(v));
  return `/calls?${q}`;
}

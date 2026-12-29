import { apiGet, apiPut } from "./client";

export const DIRECTIONS = ["internal", "outbound", "inbound"] as const;
export type Direction = (typeof DIRECTIONS)[number];

/** answered … failed come from Asterisk; voicemail = sent to a mailbox;
 * service = a call to the PBX itself; unknown = not known whether a person answered; denied … invalid are
 * refusals by RaushPBX. */
export const CALL_RESULTS = [
  "answered",
  "no-answer",
  "busy",
  "failed",
  "voicemail",
  "service",
  "unknown",
  "denied",
  "limit",
  "no-route",
  "invalid",
] as const;
export type CallResult = (typeof CALL_RESULTS)[number];

export type Call = {
  id: number;
  start: string | null;
  answer: string | null;
  end: string | null;
  duration: number;
  talk: number;
  direction: Direction;
  from_number: string;
  to_number: string;
  extension: string;
  trunk: string;
  result: CallResult;
  records: number;
  /** Voice menus the call passed; a key "-" means no valid key (the fallback was used). */
  menus: { number: string; keys: string[] }[];
};

export type CallPage = { items: Call[]; total: number; page: number; page_size: number };

export type CallSummary = {
  total: number;
  answered: number;
  inbound: number;
  outbound: number;
  internal: number;
  inbound_missed: number;
  unknown: number;
};

/** Filters as the page holds them: days are local dates (YYYY-MM-DD). */
export type CallFilters = {
  dayFrom: string;
  dayTo: string;
  extension: string;
  number: string;
  direction: Direction | "";
  result: CallResult | "";
  /** A voice menu number the call passed. */
  menu: string;
};

export const CDR_ERRORS = ["cdr.invalid_retention", "cdr.invalid_timezone", "auth.forbidden"] as const;

export const EXTENSION_FILTER = /^[0-9]{1,8}$/;
export const NUMBER_FILTER = /^\+?[0-9]{1,32}$/;

/** A local date as YYYY-MM-DD. */
export function localDay(date: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}`;
}

/** Local midnight of a YYYY-MM-DD day, plus `days`, as an ISO time (UTC). */
export function dayStart(day: string, days = 0): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d + days).toISOString();
}

export function emptyFilters(today = new Date()): CallFilters {
  const day = localDay(today);
  return { dayFrom: day, dayTo: day, extension: "", number: "", direction: "", result: "", menu: "" };
}

/** The API query for the filters; the "to" day is included. */
export function filterParams(f: CallFilters): URLSearchParams {
  const q = new URLSearchParams();
  if (f.dayFrom) q.set("from", dayStart(f.dayFrom));
  if (f.dayTo) q.set("to", dayStart(f.dayTo, 1));
  if (f.extension) q.set("extension", f.extension);
  if (f.number) q.set("number", f.number);
  if (f.direction) q.set("direction", f.direction);
  if (f.result) q.set("result", f.result);
  if (f.menu) q.set("menu", f.menu);
  return q;
}

export function timeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

export const callRecordsApi = {
  list: (f: CallFilters, page: number, pageSize: number) => {
    const q = filterParams(f);
    q.set("page", String(page));
    q.set("page_size", String(pageSize));
    return apiGet<CallPage>(`/cdr?${q}`);
  },
  summary: (f: CallFilters) => apiGet<CallSummary>(`/cdr/summary?${filterParams(f)}`),
  exportUrl: (f: CallFilters, tz = timeZone()) => {
    const q = filterParams(f);
    q.set("tz", tz);
    return `/api/cdr/export.csv?${q}`;
  },
  settings: () => apiGet<{ retention_days: number }>("/settings/call-records"),
  saveSettings: (retentionDays: number) =>
    apiPut<{ retention_days: number }>("/settings/call-records", { retention_days: retentionDays }),
};

/** Talk time as m:ss, or h:mm:ss from one hour. */
export function formatSeconds(total: number): string {
  const s = Math.max(0, Math.floor(total));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const p = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${p(m)}:${p(s % 60)}` : `${m}:${p(s % 60)}`;
}

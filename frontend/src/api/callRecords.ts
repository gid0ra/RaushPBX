import { pbxToday } from "../format";
import { apiGet, apiPut } from "./client";
import type { Recording } from "./recordings";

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
  /** Scores from 1 to 5 of the survey, one for each queue. */
  scores?: { queue: string; member: string; score: number }[];
  /** The caller might not call `extension` and was sent on: to another extension, "voicemail" or an
   * "announcement". */
  redirects?: { extension: string; to: string }[];
  /** Only for users who may listen. */
  recording?: Recording | null;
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
  /** Calls to the PBX itself (600, *97, *77): in no other count. */
  service: number;
  inbound_answered: number;
  outbound_answered: number;
};

/** Filters as the page holds them: days (YYYY-MM-DD) are those of the PBX. */
export type CallFilters = {
  dayFrom: string;
  dayTo: string;
  extension: string;
  number: string;
  direction: Direction | "";
  result: CallResult | "";
  /** A voice menu number the call passed. */
  menu: string;
  /** Only calls with a recording; for users who may listen. */
  recorded: boolean;
  /** From a number of a report: more filters, which the page only names and can take away. */
  only: Only;
};

/** Filters of the API without a field on the page. */
export const ONLY = [
  "counted", "lost", "role", "via", "weekday", "hour", "talk_from", "talk_to", "queue", "queue_result", "wait_from", "wait_to",
  "member", "member_result", "survey", "score_id",
] as const;
export type Only = Partial<Record<(typeof ONLY)[number], string>>;

export const CDR_ERRORS = ["cdr.invalid_retention", "cdr.invalid_timezone", "cdr.invalid_filter", "report.busy", "report.too_slow", "auth.forbidden"] as const;

export const EXTENSION_FILTER = /^[0-9]{1,8}$/;
export const NUMBER_FILTER = /^\+?[0-9]{1,32}$/;

export function emptyFilters(day = pbxToday()): CallFilters {
  return { dayFrom: day, dayTo: day, extension: "", number: "", direction: "", result: "", menu: "", recorded: false, only: {} };
}

const oneOf = <T extends string>(all: readonly T[], value: string | null): T | "" =>
  all.find((v) => v === value) ?? "";

/** The filters in an address such as /calls?from=2026-12-01&to=2026-12-31&direction=inbound. */
export function filtersFrom(params: URLSearchParams): CallFilters {
  const day = (key: string) => (/^\d{4}-\d{2}-\d{2}$/.test(params.get(key) ?? "") ? params.get(key)! : pbxToday());
  const only: Only = {};
  for (const key of ONLY) if (params.get(key)) only[key] = params.get(key)!;
  return {
    dayFrom: day("from"),
    dayTo: day("to"),
    extension: params.get("extension") ?? "",
    number: params.get("number") ?? "",
    direction: oneOf(DIRECTIONS, params.get("direction")),
    result: oneOf(CALL_RESULTS, params.get("result")),
    menu: params.get("menu") ?? "",
    recorded: params.get("recorded") === "true",
    only,
  };
}

/** The same filters as an address, so that the tabs, a reload and "back" keep them. */
export function filtersAddress(f: CallFilters): URLSearchParams {
  const q = filterParams({ ...f, dayFrom: "", dayTo: "" });
  if (f.dayFrom) q.set("from", f.dayFrom);
  if (f.dayTo) q.set("to", f.dayTo);
  return q;
}

/** The API query for the filters; the "to" day is included. */
export function filterParams(f: CallFilters): URLSearchParams {
  const q = new URLSearchParams();
  if (f.dayFrom) q.set("first_day", f.dayFrom);
  if (f.dayTo) q.set("last_day", f.dayTo);
  if (f.extension) q.set("extension", f.extension);
  if (f.number) q.set("number", f.number);
  if (f.direction) q.set("direction", f.direction);
  if (f.result) q.set("result", f.result);
  if (f.menu) q.set("menu", f.menu);
  if (f.recorded) q.set("recorded", "true");
  for (const [k, v] of Object.entries(f.only)) q.set(k, v);
  return q;
}

export const callRecordsApi = {
  list: (f: CallFilters, page: number, pageSize: number, signal?: AbortSignal) => {
    const q = filterParams(f);
    q.set("page", String(page));
    q.set("page_size", String(pageSize));
    return apiGet<CallPage>(`/cdr?${q}`, signal);
  },
  summary: (f: CallFilters, signal?: AbortSignal) =>
    apiGet<CallSummary>(`/cdr/summary?${filterParams(f)}`, signal),
  exportUrl: (f: CallFilters) => `/api/cdr/export.csv?${filterParams(f)}`,
  excelUrl: (f: CallFilters, language: string) =>
    `/api/cdr/export.xlsx?${filterParams(f)}&lang=${language === "fa" ? "fa" : "en"}`,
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

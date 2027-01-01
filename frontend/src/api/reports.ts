import { apiGet, apiPut } from "./client";
import type { CallResult, CallSummary, Direction } from "./callRecords";

export type Counts = CallSummary;
export type DayCounts = Counts & { date: string };
/** weekday: 1 = Monday to 7 = Sunday. */
export type HourCounts = Counts & { weekday: number; hour: number };

export type ExtensionCounts = {
  number: string;
  name: string;
  made: number;
  made_answered: number;
  received: number;
  missed: number;
  talk: number;
};

/** Where an incoming call that no person took ended. */
export const LOST = ["queue", "menu", "ring", "voicemail", "refused"] as const;
export type Lost = (typeof LOST)[number];

export type QueueNumbers = {
  entered: number;
  answered: number;
  abandoned: number;
  left: number;
  unfinished: number;
  refused: number;
  in_target: number;
  wait_average: number | null;
  wait_longest: number | null;
};
export type QueueCounts = QueueNumbers & { number: string; name: string };

export type Report = {
  first: string;
  last: string;
  totals: Counts;
  days: DayCounts[];
  hours: HourCounts[];
  extensions: ExtensionCounts[];
  lost: Record<Lost, number>;
  queue_totals: QueueNumbers;
  queues: QueueCounts[];
  /** Seconds: answered after less than this counts in in_target. */
  target: number;
  /** The first call record and the first queue event; nothing is known about the time before. */
  calls_since: string | null;
  queues_since: string | null;
};

export type WaitStep = { start: number; end: number | null; answered: number; abandoned: number; left: number };
export type QueueReport = {
  number: string;
  name: string;
  target: number;
  queues_since: string | null;
  totals: QueueNumbers;
  hours: (QueueNumbers & { hour: number })[];
  waits: WaitStep[];
  members: { number: string; name: string; answered: number; not_picked_up: number; talk: number }[];
};

export type ExtensionReport = Omit<ExtensionCounts, "missed"> & {
  calls_since: string | null;
  missed: number;
  not_taken: number;
  talk_average: number | null;
  results: { direction: Direction; result: CallResult; count: number }[];
  /** number: the queue or ring group the call came through; empty = direct. */
  sources: { number: string; name: string; count: number }[];
  days: { date: string; made: number; received: number; talk: number }[];
};

export type TrendMember = {
  number: string;
  name: string;
  answered: number;
  not_picked_up: number;
  talk_average: number | null;
  ring_average: number | null;
};
export type Trends = {
  /** Empty = all calls. */
  queue: string;
  queues: { number: string; name: string }[];
  target: number;
  calls_since: string | null;
  queues_since: string | null;
  hours: { weekday: number; hour: number; count: number }[];
  /** How many Mondays (1) to Sundays (7) something is stored about. */
  weekdays: Record<string, number>;
  lengths: { start: number; end: number | null; count: number }[];
  days: { date: string; answered: number; in_target: number }[];
  answered: number;
  members: TrendMember[];
};

export const SCALES = ["weeks", "months"] as const;
export type Scale = (typeof SCALES)[number];
export type Rates = {
  scale: Scale;
  since: string | null;
  spans: { first: string; last: string; answered: number; total: number; finished: boolean }[];
};

export type LowScore = {
  event_id: number;
  score: number;
  member: string;
  member_name: string;
  queue: string;
  queue_name: string;
  caller: string;
  start: string;
  done_at: string | null;
  done_by: string | null;
};

/** Scores of the survey after a call in a queue. */
export type SurveyReport = {
  queue: string;
  /** The first call that could have a survey. */
  since: string | null;
  asked: number;
  scored: number;
  average: number | null;
  scores: { score: number; count: number }[];
  transferred: number;
  off: number;
  members: { number: string; name: string; asked: number; scored: number; average: number | null }[];
  low_total: number;
  low_done: number;
  low: LowScore[];
  scale: Scale;
  spans: { first: string; last: string; asked: number; scored: number; average: number | null; finished: boolean }[];
};

export const REPORT_ERRORS = [
  "report.invalid_period",
  "report.period_too_long",
  "report.invalid_target",
  "report.busy",
  "report.too_slow",
  "report.no_low_score",
  "auth.forbidden",
] as const;

export type Range = { from: string; to: string };
const query = (r: Range) => new URLSearchParams(r).toString();

export const reportsApi = {
  calls: (r: Range, signal?: AbortSignal) => apiGet<Report>(`/reports/calls?${query(r)}`, signal),
  queue: (number: string, r: Range, signal?: AbortSignal) =>
    apiGet<QueueReport>(`/reports/queues/${number}?${query(r)}`, signal),
  extension: (number: string, r: Range, signal?: AbortSignal) =>
    apiGet<ExtensionReport>(`/reports/extensions/${number}?${query(r)}`, signal),
  trends: (queue: string, r: Range, signal?: AbortSignal) =>
    apiGet<Trends>(`/reports/trends?${query(r)}&queue=${queue}`, signal),
  rates: (queue: string, to: string, scale: Scale, language: string, signal?: AbortSignal) =>
    apiGet<Rates>(
      `/reports/rates?to=${to}&scale=${scale}&lang=${language === "fa" ? "fa" : "en"}&queue=${queue}`,
      signal,
    ),
  survey: (queue: string, r: Range, scale: Scale, language: string, signal?: AbortSignal) =>
    apiGet<SurveyReport>(
      `/reports/survey?${query(r)}&scale=${scale}&lang=${language === "fa" ? "fa" : "en"}&queue=${queue}`,
      signal,
    ),
  /** A low score is taken care of (or not): who and when comes back. */
  followUp: (id: number, done: boolean) =>
    apiPut<Pick<LowScore, "done_at" | "done_by">>(`/reports/survey/scores/${id}`, { done }),
  excelUrl: (r: Range, language: string) =>
    `/api/reports/calls.xlsx?${query(r)}&lang=${language === "fa" ? "fa" : "en"}`,
  saveTarget: (seconds: number) =>
    apiPut<{ answer_target: number }>("/settings/reports", { answer_target: seconds }),
};

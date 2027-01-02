import { apiDelete, apiGet, apiPost, apiPut } from "./client";
import type { RecordingRule } from "./recordings";
import { type Destination, destinationComplete, validLabel } from "./ivr";

export type MemberState = "available" | "ringing" | "in_call" | "paused" | "unavailable" | "unknown";

export type QueueMemberStatus = {
  number: string;
  display_name: string | null;
  state: MemberState;
  calls_taken: number;
  last_call_at: string | null;
};

export type QueueStatus = {
  number: string;
  name: string;
  strategy: string;
  waiting: number;
  longest_wait_seconds: number | null;
  completed: number;
  abandoned: number;
  avg_hold_seconds: number;
  avg_talk_seconds: number;
  members: QueueMemberStatus[];
  callers: { position: number; caller_id: string | null; wait_seconds: number }[];
};

export type QueueStatusList = {
  asterisk_state: "up" | "down" | "unconfigured";
  error: string | null;
  items: QueueStatus[];
  checked_at: string;
};

export const queuesApi = {
  status: () => apiGet<QueueStatusList>("/status/queues"),
};

/** Seconds as m:ss (a wait in a queue). */
export function formatWait(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// ------------------------------------------------------------- ring groups and queues

export type GroupStrategy = "ringall" | "hunt";
export const GROUP_STRATEGIES: GroupStrategy[] = ["ringall", "hunt"];

export type RingGroupInput = {
  name: string;
  members: string[];
  strategy: GroupStrategy;
  ring_time: number;
  fallback: Destination;
};
export type RingGroup = RingGroupInput & { number: string; created_at: string; updated_at: string };

export type QueueStrategy = "ringall" | "linear" | "rrmemory" | "leastrecent" | "fewestcalls" | "random";
export const QUEUE_STRATEGIES: QueueStrategy[] = ["ringall", "linear", "rrmemory", "leastrecent", "fewestcalls", "random"];

export const ANNOUNCE = ["off", "busy", "always"] as const;
export type Announce = (typeof ANNOUNCE)[number];
export type QueueInput = {
  name: string;
  members: string[];
  strategy: QueueStrategy;
  ring_time: number;
  max_wait: number;
  max_callers: number;
  wrapup_time: number;
  music: boolean;
  /** Which music; null = the standard music. */
  music_id?: number | null;
  announce: Announce;
  recording: RecordingRule;
  /** Callers from outside are asked for a score after the call. */
  survey?: boolean;
  fallback: Destination;
};
export type Queue = QueueInput & { number: string; created_at: string; updated_at: string };

export const GROUP_MIN = 2100;
export const GROUP_MAX = 2199;
export const QUEUE_MIN = 2200;
export const QUEUE_MAX = 2299;
export const MAX_MEMBERS = 20;

/** [min, max] of each number field. */
export const LIMITS = {
  ring_time: [5, 120],
  max_wait: [10, 3600],
  max_callers: [0, 100],
  wrapup_time: [0, 300],
} as const;

export const ringGroupsApi = {
  list: () => apiGet<RingGroup[]>("/ring-groups"),
  create: (body: RingGroupInput & { number: string }) => apiPost<RingGroup>("/ring-groups", body),
  update: (number: string, body: RingGroupInput) => apiPut<RingGroup>(`/ring-groups/${number}`, body),
  remove: (number: string) => apiDelete(`/ring-groups/${number}`),
};

export const callQueuesApi = {
  list: () => apiGet<Queue[]>("/queues"),
  create: (body: QueueInput & { number: string }) => apiPost<Queue>("/queues", body),
  update: (number: string, body: QueueInput) => apiPut<Queue>(`/queues/${number}`, body),
  remove: (number: string) => apiDelete(`/queues/${number}`),
};

/** Error codes the ring group and queue screens translate (errors.<code>). */
export const QUEUE_ERRORS = [
  "group.exists",
  "group.not_found",
  "group.in_use",
  "group.invalid_number",
  "group.invalid_members",
  "group.invalid_strategy",
  "group.invalid_ring_time",
  "group.fallback_self",
  "queue.exists",
  "queue.not_found",
  "queue.in_use",
  "queue.invalid_number",
  "queue.invalid_strategy",
  "queue.invalid_ring_time",
  "queue.invalid_max_wait",
  "queue.invalid_max_callers",
  "queue.invalid_wrapup_time",
  "recording.invalid_rule",
  "queue.fallback_self",
  "queue.restricted_member",
  "music.not_found",
  "music.empty",
  "survey.no_voice",
  "destination.invalid",
  "destination.unknown_extension",
  "destination.unknown_menu",
  "destination.unknown_group",
  "destination.unknown_queue",
  "trunk.invalid_label",
  "auth.forbidden",
] as const;

function inRange(value: string, [low, high]: readonly [number, number]): boolean {
  return /^[0-9]+$/.test(value) && Number(value) >= low && Number(value) <= high;
}

function validNumber(value: string, low: number, high: number): boolean {
  return /^[0-9]{4}$/.test(value.trim()) && Number(value) >= low && Number(value) <= high;
}

export function validateGroup(v: {
  number?: string;
  name: string;
  members: string[];
  ringTime: string;
  fallback: Destination;
}): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.number !== undefined && !validNumber(v.number, GROUP_MIN, GROUP_MAX)) e.number = "groups.form.numberInvalid";
  if (!validLabel(v.name)) e.name = "trunks.form.labelInvalid";
  if (v.members.length === 0) e.members = "members.needed";
  if (!inRange(v.ringTime, LIMITS.ring_time)) e.ringTime = "groups.form.ringTimeInvalid";
  if (!destinationComplete(v.fallback)) e.fallback = "destination.needed";
  return e;
}

export function validateQueue(v: {
  number?: string;
  name: string;
  members: string[];
  ringTime: string;
  maxWait: string;
  maxCallers: string;
  wrapupTime: string;
  fallback: Destination;
}): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.number !== undefined && !validNumber(v.number, QUEUE_MIN, QUEUE_MAX)) e.number = "queues.form.numberInvalid";
  if (!validLabel(v.name)) e.name = "trunks.form.labelInvalid";
  if (v.members.length === 0) e.members = "members.needed";
  if (!inRange(v.ringTime, LIMITS.ring_time)) e.ringTime = "groups.form.ringTimeInvalid";
  if (!inRange(v.maxWait, LIMITS.max_wait)) e.maxWait = "queues.form.maxWaitInvalid";
  if (!inRange(v.maxCallers, LIMITS.max_callers)) e.maxCallers = "queues.form.maxCallersInvalid";
  if (!inRange(v.wrapupTime, LIMITS.wrapup_time)) e.wrapupTime = "queues.form.wrapupInvalid";
  if (!destinationComplete(v.fallback)) e.fallback = "destination.needed";
  return e;
}

/** The first free number in a range. */
export function nextFree(used: string[], low: number, high: number): string {
  const taken = new Set(used);
  for (let n = low; n <= high; n++) if (!taken.has(String(n))) return String(n);
  return "";
}

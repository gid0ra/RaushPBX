import { apiGet } from "./client";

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

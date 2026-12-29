import { apiGet } from "./client";
import type { Direction } from "./callRecords";

export type AsteriskState = "up" | "down" | "unconfigured";

export type Status = {
  asterisk: {
    state: AsteriskState;
    version: string | null;
    started_at: string | null;
    uptime_seconds: number | null;
  };
  extensions: { total: number; enabled: number; online: number | null };
};

type Party = { number: string; name: string | null };

export type LiveCall = {
  id: string;
  direction: Direction;
  state: "talking" | "ringing" | "waiting" | "menu" | "voicemail" | "other";
  caller: Party;
  /** Who talks with the caller, or the number dialled. */
  other: Party | null;
  ringing: Party[];
  place: { kind: "queue" | "group" | "menu"; number: string; name: string | null } | null;
  trunk: string | null;
  seconds: number;
};

export type HourCount = { hour: number; total: number; answered: number; inbound_missed: number };

/** Calls of today in the PBX's time zone. */
export type Today = {
  day: string;
  timezone: string;
  hour: number;
  total: number;
  answered: number;
  inbound: number;
  outbound: number;
  internal: number;
  inbound_missed: number;
  unknown: number;
  /** Calls to the PBX itself (600, *97, *77): in no other count. */
  service: number;
  hours: HourCount[];
};

/** null = the server does not say. */
export type ServerState = {
  cpu_percent: number | null;
  cpu_count: number | null;
  memory: { total: number; used: number } | null;
  disk: { total: number; used: number; free: number; percent: number; level: "ok" | "warning" | "critical" } | null;
};

export const statusApi = {
  asterisk: () => apiGet<Status>("/status"),
  calls: () => apiGet<{ asterisk_state: AsteriskState; items: LiveCall[] }>("/status/calls"),
  today: () => apiGet<Today>("/status/today"),
  server: () => apiGet<ServerState>("/status/server"),
};

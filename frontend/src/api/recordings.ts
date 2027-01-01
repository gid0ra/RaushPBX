import { apiDelete, apiGet, apiPut } from "./client";

/** The rule of an extension or a queue. In one call "never" wins, then "always", then "ask". */
export const RECORDING_RULES = ["default", "always", "ask", "never"] as const;
export type RecordingRule = (typeof RECORDING_RULES)[number];

/** Somebody talks (`who`, `ms`), or nothing is recorded from here on because of `never`. */
export type RecordingPart = { at: number; ms: number | null; who: string[]; never: string | null };

export type Recording = {
  id: number;
  started_at: string;
  duration_ms: number;
  /** incomplete: cut off, such as by a power cut; silent: nothing was recorded, `parts` says why. */
  state: "ready" | "incomplete" | "silent";
  parts: RecordingPart[];
  /** Who speaks in each of the separate files: an extension or a trunk. */
  sides: string[];
  bytes: number;
};
/** With how loud each side is, 0 to 100, in equal pieces of the recording. */
export type RecordingDetail = Recording & { peaks: number[][] };

export type RecordingSettings = { all: boolean; keep_days: number; max_gb: number };
export type RecordingState = RecordingSettings & {
  level: "ok" | "near" | "limit" | "disk" | "unavailable";
  used_bytes: number;
  free_bytes: number | null;
  waiting: number;
};

export const KEEP_DAYS = [1, 3650] as const;
export const MAX_GB = [1, 100_000] as const;
export const RECORDINGS_KEY = ["recordings"];
export const RECORDING_SETTINGS_KEY = [...RECORDINGS_KEY, "settings"];

export const RECORDING_ERRORS = [
  "recording.not_found",
  "recording.no_audio",
  "recording.law_not_confirmed",
  "recording.invalid_keep_days",
  "recording.invalid_max_gb",
  "auth.forbidden",
] as const;

export const recordingsApi = {
  get: (id: number) => apiGet<RecordingDetail>(`/recordings/${id}`),
  remove: (id: number) => apiDelete(`/recordings/${id}`),
  audioUrl: (id: number) => `/api/recordings/${id}/audio`,
  downloadUrl: (id: number, sides: "mixed" | "separate") => `/api/recordings/${id}/download?sides=${sides}`,
  settings: () => apiGet<RecordingState>("/recordings/settings"),
  saveSettings: (body: RecordingSettings & { law_confirmed: boolean }) =>
    apiPut<RecordingState>("/recordings/settings", body),
};

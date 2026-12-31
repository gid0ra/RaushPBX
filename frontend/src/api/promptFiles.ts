import { apiDelete, apiGet, apiPost } from "./client";

export type PromptState = "default" | "replaced" | "waiting" | "missing";
export type PromptArea = "calls" | "test" | "queue" | "voicemail" | "numbers" | "dates" | "survey";
export type PromptTone =
  | "calm" | "neutral" | "warm" | "guide" | "options" | "joined" | "expect" | "open" | "short" | "end";

/** One system prompt. `no` is its row on the recording sheet and never changes. */
export type Prompt = {
  no: number;
  name: string;
  area: PromptArea;
  tone: PromptTone;
  text: string;
  piece: boolean;
  state: PromptState;
  can_go_back: boolean;
  has_audio: boolean;
};
export type PromptList = {
  voice: string;
  language: string;
  percent: number;
  pieces: number;
  pieces_missing: number;
  prompts: Prompt[];
};
export type SoundProblem = "silent" | "quiet" | "distorted" | "noisy" | "cut_off" | "long" | "short";
export type SoundReport = { duration_ms: number; level_db: number; problems: SoundProblem[] };
export type PendingSound = { token: string; before: SoundReport; after: SoundReport };

export const PROMPT_FILE_ERRORS = [
  "prompts.voice_not_installed",
  "prompts.unknown",
  "prompts.no_previous",
  "prompts.no_audio",
  "prompts.pending_gone",
  "prompts.too_long",
  "prompts.recording_over",
  "prompts.unsupported_format",
  "sound.invalid_extension",
  "sound.too_large",
  "sound.invalid_file",
  "sound.convert_failed",
  "sound.converter_missing",
  "sound.storage_off",
] as const;

const path = (voice: string, no: number) => `/prompts/files/${encodeURIComponent(voice)}/${no}`;

export const promptFilesApi = {
  list: (voice: string) => apiGet<PromptList>(`/prompts/files/${encodeURIComponent(voice)}`),
  upload: (voice: string, no: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiPost<PendingSound>(`${path(voice, no)}/upload`, form);
  },
  /** The extension may record this prompt with *77 for a few minutes. */
  record: (voice: string, no: number, extension: string) =>
    apiPost<{ token: string; extension: string; until: string }>(`${path(voice, no)}/recording`, { extension }),
  /** null: nothing was recorded yet. */
  arrived: (token: string) => apiGet<PendingSound | null>(`/prompts/pending/${token}`),
  sheetUrl: (voice: string, lang: string, missing: boolean) =>
    `/api/prompts/files/${encodeURIComponent(voice)}/sheet.xlsx?lang=${lang === "fa" ? "fa" : "en"}&missing=${missing}`,
  use: (token: string, prepared: boolean) => apiPost<void>(`/prompts/pending/${token}/use`, { prepared }),
  cancel: (token: string) => apiDelete(`/prompts/pending/${token}`),
  previous: (voice: string, no: number) => apiPost<void>(`${path(voice, no)}/previous`),
  toDefault: (voice: string, no: number) => apiPost<void>(`${path(voice, no)}/default`),
  audioUrl: (voice: string, no: number) => `/api${path(voice, no)}/audio/current`,
  pendingUrl: (token: string, version: "before" | "after") => `/api/prompts/pending/${token}/${version}`,
};

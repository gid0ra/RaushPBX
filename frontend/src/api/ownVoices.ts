import { apiDelete, apiGet, apiPost } from "./client";
import { PROMPT_FILE_ERRORS, type SoundProblem } from "./promptFiles";

export const MAX_ZIP_BYTES = 100 * 1024 * 1024;

export type NewVoice = {
  name: string;
  language: string;
  gender: "male" | "female" | null;
  source: string;
  license: string;
};
export type ZipPrompt = {
  no: number;
  name: string;
  text: string;
  replaces: boolean;
  problems: SoundProblem[];
  /** Why this one file cannot be used. */
  error: string | null;
};
export type ZipReport = {
  voice: string;
  working: boolean;
  done: number;
  total: number;
  error: string | null;
  prompts: ZipPrompt[];
  missing: number;
  doubled: string[];
  twice: string[];
  unknown: string[];
  unknown_count: number;
  ignored: number;
};

export const OWN_VOICE_ERRORS = [
  ...PROMPT_FILE_ERRORS,
  "prompts.language_unknown",
  "prompts.too_many_voices",
  "prompts.voice_in_use",
  "prompts.voice_not_own",
  "prompts.zip_busy",
  "prompts.zip_failed",
  "prompts.zip_not_ready",
  "prompts.zip_refused",
  "prompts.zip_too_large",
] as const;

export const ownVoicesApi = {
  add: (voice: NewVoice) => apiPost<{ id: string }>("/prompts/voices", voice),
  remove: (id: string) => apiDelete(`/prompts/voices/${encodeURIComponent(id)}`),
  uploadZip: (id: string, file: File) =>
    apiPost<{ token: string }>(`/prompts/voices/${encodeURIComponent(id)}/zip`, file, {
      "Content-Type": "application/zip",
    }),
  zip: (token: string) => apiGet<ZipReport>(`/prompts/zips/${token}`),
  zipUrl: (token: string, no: number, prepared: boolean) =>
    `/api/prompts/zips/${token}/${no}/${prepared ? "after" : "before"}`,
  useZip: (token: string, prepared: boolean) => apiPost<void>(`/prompts/zips/${token}/use`, { prepared }),
  cancelZip: (token: string) => apiDelete(`/prompts/zips/${token}`),
};

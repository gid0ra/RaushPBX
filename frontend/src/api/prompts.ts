import { apiGet, apiPost, apiPut } from "./client";

/** A voice of the system prompts. Names come with the voice, so a new one needs no new text here. */
export type Voice = {
  id: string;
  language: string;
  names: Record<string, string>;
  gender: string | null;
  preselected: boolean;
  /** Added by an admin; the others are part of RaushPBX. */
  own?: boolean;
  /** Made by a computer. */
  computer?: boolean;
  source?: string;
  license?: string;
};
export type Prompts = { voice: string; voices: Voice[]; suggest: boolean };

export const PROMPTS_KEY = ["prompts"];
export const PROMPTS_ERRORS = ["prompts.voice_not_installed"] as const;

export const promptsApi = {
  get: () => apiGet<Prompts>("/prompts"),
  save: (voice: string) => apiPut<Prompts>("/prompts", { voice }),
  noThanks: () => apiPost<void>("/prompts/hint"),
  sampleUrl: (voice: string) => `/api/prompts/samples/${encodeURIComponent(voice)}`,
};

/** The voice offered first for a language; undefined when that language has no prompts. */
export function firstVoice(voices: Voice[], language: string): Voice | undefined {
  const own = voices.filter((v) => v.language === language);
  return own.find((v) => v.preselected) ?? own[0];
}

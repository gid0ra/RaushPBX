import { apiGet, apiPost } from "./client";
import type { Voice } from "./prompts";

export type SetupState = { needed: boolean; language: string | null; restoring: boolean; restore_error: string | null };
export type Suggestions = { phone: string[]; management: string[]; your_address: string | null; can_check_updates: boolean };
export type SetupInput = {
  code: string;
  language: string;
  username: string;
  password: string;
  phone: string[];
  management: string[];
  timezone: string;
  voice: string | null;
  update_check: boolean | null;
};

export const SETUP_KEY = ["setup"];

export const setupApi = {
  voices: () => apiGet<Voice[]>("/setup/voices"),
  sampleUrl: (voice: string) => `/api/setup/voices/${encodeURIComponent(voice)}/sample`,
  state: () => apiGet<SetupState>("/setup"),
  check: (code: string) => apiPost<Suggestions>("/setup/check", { code }),
  upload: (code: string, file: File) =>
    apiPost<{ name: string }>(`/setup/backup?name=${encodeURIComponent(file.name)}`, file, {
      "X-Setup-Code": code,
    }),
  restore: (code: string, name: string, passphrase: string) =>
    apiPost<void>("/setup/restore", { code, name, passphrase }),
  finish: (input: SetupInput) => apiPost<void>("/setup", input),
};

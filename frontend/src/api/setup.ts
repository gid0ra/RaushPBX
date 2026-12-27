import { apiGet, apiPost } from "./client";

export type SetupState = { needed: boolean; language: string | null };
export type Suggestions = { phone: string[]; management: string[]; your_address: string | null };
export type SetupInput = {
  code: string;
  language: string;
  username: string;
  password: string;
  phone: string[];
  management: string[];
  timezone: string;
};

export const SETUP_KEY = ["setup"];

export const setupApi = {
  state: () => apiGet<SetupState>("/setup"),
  check: (code: string) => apiPost<Suggestions>("/setup/check", { code }),
  finish: (input: SetupInput) => apiPost<void>("/setup", input),
};

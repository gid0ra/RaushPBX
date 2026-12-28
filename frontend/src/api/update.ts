import { apiGet, apiPost } from "./client";

export type Update = {
  version: string;
  unavailable: string | null;
  running: boolean;
  state: string | null;
  target: string | null;
  error: string | null;
  detail: string | null;
  checked: number | null;
  check_error: string | null;
  latest: { version: string; notes: string } | null;
  active_calls: number | null;
};

export const UPDATE_KEY = ["update"];

export const updateApi = {
  get: () => apiGet<Update>("/update"),
  check: () => apiPost<void>("/update/check"),
  install: (version: string) => apiPost<void>("/update/install", { version }),
};

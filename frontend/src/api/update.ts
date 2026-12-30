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
  /** Looks at GitHub once a day; null: nobody was asked yet, so it does not. */
  auto_check: boolean | null;
  active_calls: number | null;
};

export const UPDATE_KEY = ["update"];

export const updateApi = {
  get: () => apiGet<Update>("/update"),
  check: () => apiPost<void>("/update/check"),
  auto: (enabled: boolean) => apiPost<void>("/update/auto", { enabled }),
  install: (version: string) => apiPost<void>("/update/install", { version }),
};

export const RELEASES_URL = "https://github.com/gid0ra/RaushPBX/releases";

/** Nothing tells this server about security updates: somebody has to look. */
export const checkedByHand = (u: Update) => !!u.unavailable || u.auto_check !== true;

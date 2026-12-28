import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export type BackupFile = { name: string; size: number; created: string };

export type BackupSettings = {
  enabled: boolean;
  /** HH:MM in the time zone of the phone system. */
  time: string;
  /** 0 = Monday; null = every day. */
  weekday: number | null;
};

export type Backups = BackupSettings & {
  available: boolean;
  running: boolean;
  passphrase_set: boolean;
  timezone: string;
  keep: number;
  last_at: string | null;
  last_error: string | null;
  last_good: string | null;
  free: number | null;
  files: BackupFile[];
};

const PATH = "/backups";

export const BACKUPS_KEY = ["backups"];
export const backupUrl = (name: string) => `/api${PATH}/${name}`;

export const backupsApi = {
  get: () => apiGet<Backups>(PATH),
  create: () => apiPost<Backups>(PATH),
  save: (body: BackupSettings & { passphrase?: string }) => apiPut<Backups>(`${PATH}/settings`, body),
  remove: (name: string) => apiDelete(`${PATH}/${name}`),
};

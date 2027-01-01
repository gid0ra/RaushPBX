import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export type BackupFile = { name: string; size: number; created: string };

export type BackupSettings = {
  enabled: boolean;
  /** HH:MM in the time zone of the phone system. */
  time: string;
  /** 0 = Monday; null = every day. */
  weekday: number | null;
  /** Recordings of calls are in new backups too. */
  recordings: boolean;
};

export type BackupTarget = {
  kind: "sftp" | "smb";
  host: string;
  port: number | null;
  share: string;
  folder: string;
  username: string;
  fingerprint: string | null;
};

export type BackupTargetInput = Omit<BackupTarget, "fingerprint"> & { password?: string; host_key?: string };

export type HostKey = { host_key: string; fingerprint: string };

export type BackupProblem = "backup_failed" | "copy_failed" | "overdue";

export type Backups = BackupSettings & {
  available: boolean;
  running: boolean;
  passphrase_set: boolean;
  recordings_bytes: number;
  timezone: string;
  keep: number;
  last_at: string | null;
  last_error: string | null;
  last_good: string | null;
  free: number | null;
  files: BackupFile[];
  problems: BackupProblem[];
  target: BackupTarget | null;
  restoring: boolean;
  restore_at: string | null;
  restore_error: string | null;
  copy_at: string | null;
  copy_error: string | null;
  copy_good: string | null;
};

const PATH = "/backups";

export const BACKUPS_KEY = ["backups"];
export const backupUrl = (name: string) => `/api${PATH}/${name}`;

export const backupsApi = {
  get: () => apiGet<Backups>(PATH),
  create: () => apiPost<Backups>(PATH),
  save: (body: BackupSettings & { passphrase?: string }) => apiPut<Backups>(`${PATH}/settings`, body),
  hostKey: (host: string, port: number | null) =>
    apiPost<HostKey>(`${PATH}/target/host-key`, { host, port }),
  saveTarget: (body: BackupTargetInput) => apiPut<Backups>(`${PATH}/target`, body),
  removeTarget: () => apiDelete(`${PATH}/target`),
  upload: (file: File) => apiPost<Backups>(`${PATH}/upload?name=${encodeURIComponent(file.name)}`, file),
  restore: (name: string, passphrase: string) => apiPost<Backups>(`${PATH}/${name}/restore`, { passphrase }),
  remove: (name: string) => apiDelete(`${PATH}/${name}`),
};

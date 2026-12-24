import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "./client";

/** Where a call goes. `repeat` exists only on menu keys. */
export type DestType = "extension" | "menu" | "group" | "queue" | "voicemail" | "hangup" | "repeat";
/** Destination types that name a number (target). */
export const TARGET_TYPES = ["extension", "menu", "group", "queue", "voicemail"] as const;
export type TargetType = (typeof TARGET_TYPES)[number];

export function hasTarget(type: DestType): type is TargetType {
  return (TARGET_TYPES as readonly string[]).includes(type);
}
export type Destination = { type: DestType; target?: string | null };

export type Sound = {
  id: number;
  label: string;
  duration_ms: number | null;
  source: "upload" | "phone" | null;
  version: number;
  asterisk_name: string;
  updated_at: string;
};

export type Recording = { sound_id: number; extension: string; until: string };

export type MenuOption = Destination & { key: string };

export type Menu = {
  number: string;
  name: string;
  greeting_sound_id: number | null;
  invalid_sound_id: number | null;
  timeout: number;
  tries: number;
  direct_dial: boolean;
  options: MenuOption[];
  fallback: Destination;
};

export type Day = "sun" | "mon" | "tue" | "wed" | "thu" | "fri" | "sat";
export type TimeRange = { days: Day[]; start: string; end: string };
export type Holiday = { date: string; label: string };

export type Schedule = {
  id: number;
  name: string;
  ranges: TimeRange[];
  holidays: Holiday[];
  open_now: boolean;
  timezone: string;
};

export type ScheduleInput = { name: string; ranges: TimeRange[]; holidays: Holiday[] };

export const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#"] as const;
/** Week order for Iran: Saturday first. */
export const DAYS: Day[] = ["sat", "sun", "mon", "tue", "wed", "thu", "fri"];
export const MENU_MIN = 2000;
export const MENU_MAX = 2099;
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

/** Error codes the voice menu screens translate (errors.<code>). */
export const IVR_ERRORS = [
  "sound.not_found",
  "sound.invalid_label",
  "sound.in_use",
  "sound.no_audio",
  "sound.too_large",
  "sound.too_long",
  "sound.unsupported_format",
  "sound.invalid_file",
  "sound.convert_failed",
  "sound.converter_missing",
  "sound.storage_off",
  "sound.invalid_extension",
  "menu.exists",
  "menu.not_found",
  "menu.in_use",
  "menu.invalid_number",
  "menu.invalid_key",
  "menu.duplicate_key",
  "menu.invalid_options",
  "menu.invalid_timeout",
  "menu.invalid_tries",
  "menu.unknown_sound",
  "destination.invalid",
  "destination.unknown_extension",
  "destination.unknown_menu",
  "destination.unknown_group",
  "destination.unknown_queue",
  "destination.unknown_voicemail",
  "schedule.exists",
  "schedule.not_found",
  "schedule.in_use",
  "schedule.invalid_time",
  "schedule.invalid_days",
  "schedule.invalid_ranges",
  "schedule.invalid_date",
  "schedule.duplicate_date",
  "schedule.invalid_holidays",
  "settings.invalid_timezone",
  "inbound.closed_needed",
  "inbound.unknown_schedule",
  "extension.in_use",
  "trunk.invalid_label",
  "auth.forbidden",
] as const;

export const soundsApi = {
  list: () => apiGet<Sound[]>("/sounds"),
  create: (label: string) => apiPost<Sound>("/sounds", { label }),
  rename: (id: number, label: string) => apiPatch<Sound>(`/sounds/${id}`, { label }),
  remove: (id: number) => apiDelete(`/sounds/${id}`),
  upload: (id: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiPut<Sound>(`/sounds/${id}/audio`, form);
  },
  audioUrl: (s: Sound) => `/api/sounds/${s.id}/audio?v=${s.version}`,
  recording: () => apiGet<Recording | null>("/sounds/recording"),
  record: (id: number, extension: string) =>
    apiPut<Recording>(`/sounds/${id}/recording`, { extension }),
  stopRecording: () => apiDelete("/sounds/recording"),
};

export const menusApi = {
  list: () => apiGet<Menu[]>("/menus"),
  create: (body: Menu) => apiPost<Menu>("/menus", body),
  update: (number: string, body: Omit<Menu, "number">) => apiPut<Menu>(`/menus/${number}`, body),
  remove: (number: string) => apiDelete(`/menus/${number}`),
};

export const schedulesApi = {
  list: () => apiGet<Schedule[]>("/schedules"),
  create: (body: ScheduleInput) => apiPost<Schedule>("/schedules", body),
  update: (id: number, body: ScheduleInput) => apiPut<Schedule>(`/schedules/${id}`, body),
  remove: (id: number) => apiDelete(`/schedules/${id}`),
};

const LABEL_FORBIDDEN = /["<>;\\]/;
const TIME = /^([01][0-9]|2[0-4]):[0-5][0-9]$/;

export function validLabel(value: string): boolean {
  const v = value.trim();
  return v.length >= 1 && v.length <= 64 && !LABEL_FORBIDDEN.test(v);
}

export function destinationComplete(d: Destination): boolean {
  return d.type === "hangup" || d.type === "repeat" || !!d.target;
}

/** Only type and target, as the API takes them. */
export function cleanDest(d: Destination): Destination {
  return hasTarget(d.type) ? { type: d.type, target: d.target } : { type: d.type };
}

export function validateMenu(v: {
  number?: string;
  name: string;
  timeout: string;
  tries: string;
  options: MenuOption[];
  fallback: Destination;
}): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.number !== undefined) {
    const n = Number(v.number.trim());
    if (!/^[0-9]{4}$/.test(v.number.trim()) || n < MENU_MIN || n > MENU_MAX) e.number = "menus.form.numberInvalid";
  }
  if (!validLabel(v.name)) e.name = "trunks.form.labelInvalid";
  if (!/^[0-9]+$/.test(v.timeout) || Number(v.timeout) < 1 || Number(v.timeout) > 30) {
    e.timeout = "menus.form.timeoutInvalid";
  }
  if (!/^[0-9]+$/.test(v.tries) || Number(v.tries) < 1 || Number(v.tries) > 5) e.tries = "menus.form.triesInvalid";
  const keys = v.options.map((o) => o.key);
  v.options.forEach((o, i) => {
    if (keys.indexOf(o.key) !== i) e[`option-${i}`] = "menus.form.keyTwice";
    else if (!destinationComplete(o)) e[`option-${i}`] = "destination.needed";
  });
  if (!destinationComplete(v.fallback)) e.fallback = "destination.needed";
  return e;
}

export function validateSchedule(v: ScheduleInput): Record<string, string> {
  const e: Record<string, string> = {};
  if (!validLabel(v.name)) e.name = "trunks.form.labelInvalid";
  v.ranges.forEach((r, i) => {
    if (r.days.length === 0) e[`range-${i}`] = "hours.form.daysNeeded";
    else if (!TIME.test(r.start) || !TIME.test(r.end) || r.start === "24:00" || r.start >= r.end) {
      e[`range-${i}`] = "hours.form.timeInvalid";
    }
  });
  const dates = v.holidays.map((h) => h.date);
  v.holidays.forEach((h, i) => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(h.date)) e[`holiday-${i}`] = "hours.form.dateInvalid";
    else if (dates.indexOf(h.date) !== i) e[`holiday-${i}`] = "hours.form.dateTwice";
    else if (h.label.trim() && !validLabel(h.label)) e[`holiday-${i}`] = "trunks.form.labelInvalid";
  });
  return e;
}

/** "1:05" for a sound length. */
export function formatDuration(ms: number | null): string {
  if (ms == null) return "";
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

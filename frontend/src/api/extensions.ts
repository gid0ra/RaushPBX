import type { ImportReport } from "../components/ImportDialog";
import { apiDelete, apiGet, apiPatch, apiPost } from "./client";
import type { RecordingRule } from "./recordings";
import type { Vendor } from "./phones";
import type { Permission } from "./trunks";

/** A second call while the extension is in one; "default" follows the call settings. */
export const CALL_WAITING = ["default", "on", "off"] as const;
export type CallWaiting = (typeof CALL_WAITING)[number];

export type Extension = {
  number: string;
  display_name: string;
  /** "" = none. */
  department: string;
  enabled: boolean;
  call_permission: Permission;
  outbound_caller_id: string | null;
  call_waiting: CallWaiting;
  recording: RecordingRule;
  voicemail: boolean;
  created_at: string;
  updated_at: string;
};

export type ExtensionInput = {
  display_name: string;
  department: string;
  enabled: boolean;
  call_permission: Permission;
  outbound_caller_id: string | null;
  call_waiting: CallWaiting;
  recording: RecordingRule;
  voicemail: boolean;
  /** New voicemail PIN; left out = keep (or generate when voicemail is turned on). */
  voicemail_pin?: string;
};

/** The step-by-step form: everything in it is made together, or nothing. */
export type SetupInput = {
  /** The same one sent again makes nothing twice. */
  request_id: string;
  number: string;
  display_name: string;
  department: string;
  call_permission: Permission;
  voicemail: boolean;
  new_phone?: { mac: string; vendor: Vendor; model: string };
  /** MAC of a phone in the list that has no extension. */
  listed_phone?: string;
  user?: { username: string; role: string };
};
export type SetupResult = {
  extension: Extension;
  phone: string | null;
  /** The password is in no other answer; null when the request had been carried out before. */
  user: { username: string; password: string | null } | null;
  repeated: boolean;
};
/** `number`: the lowest one that is free; null = all are in use. */
export type FreeNumber = { number: string | null; lowest: number; highest: number };

export type ExtensionPage = { items: Extension[]; total: number; page: number; page_size: number };

export type ExtensionState = "online" | "unreachable" | "offline" | "disabled" | "unknown";

export type Contact = {
  ip: string | null;
  port: number | null;
  user_agent: string | null;
  status: string;
  rtt_ms: number | null;
  expires_at: string | null;
};

export type ExtensionStatus = {
  number: string;
  display_name: string;
  enabled: boolean;
  state: ExtensionState;
  contacts: Contact[];
  /** A phone on the Phones page uses this extension. */
  has_phone: boolean;
};

export type ExtensionStatusList = {
  asterisk_state: "up" | "down" | "unconfigured";
  items: ExtensionStatus[];
};

export type Secret = { number: string; password: string };
export type Pin = { number: string; pin: string };

export type RowError = { row: number; field: string; code: string; message: string };

export type { ImportReport } from "../components/ImportDialog";

/** Error codes the extension screens translate (errors.<code>). */
export const EXTENSION_ERRORS = [
  "extension.exists",
  "extension.not_found",
  "extension.invalid_number",
  "extension.out_of_range",
  "extension.invalid_name",
  "extension.invalid_department",
  "extension.weak_password",
  "extension.invalid_call_permission",
  "extension.invalid_call_waiting",
  "recording.invalid_rule",
  "extension.invalid_caller_id",
  "extension.invalid_voicemail_pin",
  "extension.trivial_voicemail_pin",
  "extension.no_voicemail",
  "extension.in_use",
  "voicemail.unavailable",
  "extension.duplicate_in_file",
  "csv.invalid_boolean",
  "csv.invalid_encoding",
  "csv.missing_columns",
  "csv.too_large",
  "csv.too_many_rows",
  "auth.forbidden",
] as const;

export const DEPARTMENTS_KEY = ["extensions", "departments"];

const enc = encodeURIComponent;

export const extensionsApi = {
  list: (search: string, department: string, page: number, pageSize: number) => {
    const q = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (department) q.set("department", department);
    if (search) q.set("search", search);
    return apiGet<ExtensionPage>(`/extensions?${q}`);
  },
  get: (number: string) => apiGet<Extension>(`/extensions/${enc(number)}`),
  status: () => apiGet<ExtensionStatusList>("/status/extensions"),
  freeNumber: () => apiGet<FreeNumber>("/extensions/free-number"),
  departments: () => apiGet<string[]>("/extensions/departments"),
  setUp: (body: SetupInput) => apiPost<SetupResult>("/extensions/setup", body),
  /** Does Asterisk know the extension? null = it cannot be asked. */
  active: (number: string) => apiGet<{ active: boolean | null }>(`/extensions/${enc(number)}/active`),
  /** All extensions (for pickers); the API pages at most 200 at a time. */
  all: async () => {
    const items: Extension[] = [];
    for (let page = 1; ; page++) {
      const res = await apiGet<ExtensionPage>(`/extensions?page=${page}&page_size=200`);
      items.push(...res.items);
      if (items.length >= res.total || res.items.length === 0) return items;
    }
  },
  update: (number: string, body: Partial<ExtensionInput>) =>
    apiPatch<Extension>(`/extensions/${enc(number)}`, body),
  remove: (number: string) => apiDelete(`/extensions/${enc(number)}`),
  reveal: (number: string) => apiGet<Secret>(`/extensions/${enc(number)}/secret`),
  /** A new SIP password; ``length`` 12 for older Cisco phones that refuse long ones. */
  regenerate: (number: string, length?: number) =>
    apiPost<Secret>(`/extensions/${enc(number)}/regenerate-secret${length ? `?length=${length}` : ""}`),
  revealPin: (number: string) => apiGet<Pin>(`/extensions/${enc(number)}/voicemail-pin`),
  regeneratePin: (number: string) => apiPost<Pin>(`/extensions/${enc(number)}/regenerate-voicemail-pin`),
  import: (file: File, dryRun: boolean) => {
    const form = new FormData();
    form.append("file", file);
    return apiPost<ImportReport>(`/extensions/import?dry_run=${dryRun}`, form);
  },
};

/** Download links (same-origin, the session cookie goes along). */
export const EXPORT_URL = "/api/extensions/export";
export const EXPORT_WITH_SECRETS_URL = "/api/extensions/export?include_secrets=true";
export const TEMPLATE_URL = "/api/extensions/import/template";

const FORBIDDEN_NAME = /["<>;\\]/;

/** Easy to guess (same rule as the API): the extension number, one digit repeated, a run up or
 * down such as 1234 or 9876. */
export function trivialPin(pin: string, number: string): boolean {
  if (pin === number) return true;
  const steps = new Set<number>();
  for (let i = 1; i < pin.length; i++) steps.add(Number(pin[i]) - Number(pin[i - 1]));
  const [step] = [...steps];
  return steps.size === 1 && step !== undefined && Math.abs(step) <= 1;
}

/** Client-side checks that mirror the API; the API stays the authority. */
export function validateExtension(values: {
  number?: string;
  /** For the PIN rule when the number is not edited. */
  current?: string;
  display_name: string;
  department?: string;
  voicemail_pin?: string;
}): Record<string, string> {
  const errors: Record<string, string> = {};
  if (values.number !== undefined) {
    const n = values.number.trim();
    if (!/^[1-9][0-9]*$/.test(n)) errors.number = "extensions.form.numberInvalid";
  }
  const name = values.display_name.trim().replace(/\s+/g, " ");
  if (name.length < 1 || name.length > 64 || FORBIDDEN_NAME.test(name)) {
    errors.display_name = "extensions.form.nameInvalid";
  }
  const department = (values.department ?? "").trim().replace(/\s+/g, " ");
  if (department.length > 64 || FORBIDDEN_NAME.test(department)) {
    errors.department = "extensions.form.departmentInvalid";
  }
  const pin = values.voicemail_pin ?? "";
  if (pin) {
    if (!/^[0-9]{4,8}$/.test(pin)) errors.voicemail_pin = "extensions.form.pinInvalid";
    else if (trivialPin(pin, (values.number ?? values.current ?? "").trim())) {
      errors.voicemail_pin = "extensions.form.pinTrivial";
    }
  }
  return errors;
}

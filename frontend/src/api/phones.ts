import type { ImportReport } from "../components/ImportDialog";
import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export const VENDORS = ["yealink", "grandstream", "cisco-mpp", "cisco-79xx", "generic"] as const;
export type Vendor = (typeof VENDORS)[number];

export type Phone = {
  /** 12 lowercase hex digits. */
  mac: string;
  vendor: Vendor;
  model: string;
  /** Extension of account 1. */
  extension: string | null;
  /** Extensions of all accounts in order; null = the account is not in use. */
  accounts: (string | null)[];
  /** Accounts this brand and model can have. */
  max_accounts: number;
  label: string;
  /** Cisco 79xx: firmware load to run; empty = keep the phone's own. */
  firmware: string;
  has_link: boolean;
  fetched_at: string | null;
  fetched_ip: string | null;
  /** null = the web password of this brand cannot be set. */
  web_password: WebPasswordState | null;
  /** old = something the phone uses was changed after its last fetch; unknown = not known yet. */
  settings_state: "never" | "unknown" | "current" | "old";
  /** Extensions the phone still works with until it fetches its settings. */
  old_extensions: string[];
  created_at: string;
  updated_at: string;
};

/** The password of the phone's own web page: the phone's own one or the default for all phones. */
export type WebPasswordState = {
  source: "phone" | "default" | null;
  set_at: string | null;
  /** The phone fetched its file after the last change; whether it took the password is unknown. */
  fetched: boolean;
  /** The phone once fetched a password, and keeps it. */
  earlier: boolean;
};

export type RevealedWebPassword = { username: string; password: string; source: string };
export type DefaultWebPassword = { enabled: boolean; set_at: string | null };

export type PhoneLink = {
  url: string | null;
  file_name: string;
  file_url: string | null;
  fetched_at: string | null;
  fetched_ip: string | null;
};

export type PhoneUpdate = {
  settings_state: Phone["settings_state"];
  old_extensions: string[];
  fetched_at: string | null;
  /** Extensions this phone is registered with now. */
  registered: string[];
  /** ready = it can be told to fetch its settings; otherwise why not. */
  send: "ready" | "unsupported" | "no_extension" | "not_registered" | "other_address" | "in_call" | "no_asterisk";
  sent_at: string | null;
  /** Decided by the phone's fetch: "sent" alone is not success. */
  result: "waiting" | "fetched" | "not_fetched" | null;
};

export type SoftphoneLink = {
  url: string;
  qr: string;
  expires_in: number;
  server: string;
  port: number;
  username: string;
};

/** Cisco 79xx over TFTP: the phone's own file opens on request (15 minutes, or until its
 * extensions have registered). */
export type TftpState = {
  server: string | null;
  file_name: string;
  open: boolean;
  expires_in: number | null;
  registration_check: boolean | null;
  fetched_at: string | null;
  fetched_ip: string | null;
  /** While open: extensions that have not registered yet; null = not known. */
  missing: string[] | null;
  password_length: number | null;
  password_lengths: Record<string, number>;
};

/** Accounts by brand and model; the same list as in the API (rpbx.phones.ACCOUNTS). */
const ACCOUNTS: { vendor: Vendor; model: RegExp; most: number }[] = [
  { vendor: "grandstream", model: /gxp[ -]?1625(?![0-9])/i, most: 2 },
  { vendor: "cisco-79xx", model: /(?<![0-9])7940(?![0-9])/, most: 2 },
];

export function maxAccounts(vendor: Vendor, model: string): number {
  return ACCOUNTS.find((a) => a.vendor === vendor && a.model.test(model))?.most ?? 1;
}

/** The extensions of the accounts in use. */
export const extensionsOf = (phone: Phone) => phone.accounts.filter((n) => n !== null);

export type PhoneInput = {
  vendor: Vendor;
  model: string;
  accounts: (string | null)[];
  label: string;
  firmware: string;
  /** Not sent = no change; "" = remove. */
  web_password?: string;
};

/** What each brand accepts; the same rules as the API (rpbx.web_password). */
const WEB_PASSWORD_RULES: Partial<
  Record<Vendor, { min: number; max: number; kinds: number; repeats?: number; refused?: RegExp }>
> = {
  yealink: { min: 8, max: 32, kinds: 3, repeats: 3, refused: /[:#"']/ },
  grandstream: { min: 6, max: 25, kinds: 1 },
  "cisco-mpp": { min: 8, max: 127, kinds: 3 },
};
export const WEB_PASSWORD_VENDORS = Object.keys(WEB_PASSWORD_RULES) as Vendor[];

export function validWebPassword(password: string, vendors: Vendor[]): boolean {
  const kinds = [/[a-z]/, /[A-Z]/, /[0-9]/, /[^A-Za-z0-9]/].filter((k) => k.test(password)).length;
  const longest = Math.max(0, ...(password.match(/(.)\1*/g) ?? []).map((run) => run.length));
  return (
    /^[!-~]+$/.test(password) &&
    vendors.every((vendor) => {
      const rule = WEB_PASSWORD_RULES[vendor];
      return (
        !!rule &&
        password.length >= rule.min &&
        password.length <= rule.max &&
        kinds >= rule.kinds &&
        longest <= (rule.repeats ?? Infinity) &&
        !rule.refused?.test(password)
      );
    })
  );
}

/** Error codes the phone screens translate (errors.<code>). */
export const PHONE_ERRORS = [
  "phone.invalid_mac",
  "phone.invalid_vendor",
  "phone.invalid_model",
  "phone.invalid_label",
  "phone.invalid_firmware",
  "phone.not_tftp",
  "phone.invalid_web_password",
  "phone.no_web_password",
  "phone.web_password_not_set",
  "phone.exists",
  "phone.has_extension",
  "phone.not_found",
  "phone.unknown_extension",
  "phone.extension_taken",
  "phone.extension_twice",
  "phone.too_many_accounts",
  "phone.duplicate_in_file",
  "phone.no_extension",
  "phone.no_server_address",
  "phone.send_unsupported",
  "phone.send_not_registered",
  "phone.send_other_address",
  "phone.send_in_call",
  "phone.send_no_asterisk",
  "extension.not_found",
  "csv.invalid_encoding",
  "csv.missing_columns",
  "csv.too_large",
  "csv.too_many_rows",
  "auth.forbidden",
] as const;

export const PHONES_EXPORT_URL = "/api/phones/export";
export const PHONES_TEMPLATE_URL = "/api/phones/import/template";

export const phonesApi = {
  list: () => apiGet<Phone[]>("/phones"),
  create: (body: PhoneInput & { mac: string }) => apiPost<Phone>("/phones", body),
  update: (mac: string, body: PhoneInput) => apiPut<Phone>(`/phones/${mac}`, body),
  remove: (mac: string) => apiDelete(`/phones/${mac}`),
  updateState: (mac: string) => apiGet<PhoneUpdate>(`/phones/${mac}/update`),
  sendUpdate: (mac: string) => apiPost<PhoneUpdate>(`/phones/${mac}/update`),
  link: (mac: string) => apiGet<PhoneLink>(`/phones/${mac}/provisioning`),
  renewLink: (mac: string) => apiPost<PhoneLink>(`/phones/${mac}/provisioning`),
  revokeLink: (mac: string) => apiDelete(`/phones/${mac}/provisioning`),
  softphoneLink: (number: string) => apiPost<SoftphoneLink>(`/phones/softphone/${number}`),
  tftp: (mac: string) => apiGet<TftpState>(`/phones/${mac}/tftp`),
  openTftp: (mac: string) => apiPost<TftpState>(`/phones/${mac}/tftp`),
  closeTftp: (mac: string) => apiDelete(`/phones/${mac}/tftp`),
  config: (mac: string) => apiGet<{ file_name: string; content: string; web_password_hidden: boolean }>(`/phones/${mac}/config`),
  webPassword: (mac: string) => apiGet<RevealedWebPassword>(`/phones/${mac}/web-password`),
  generateWebPassword: () => apiPost<RevealedWebPassword>("/settings/phones/web-password/generate"),
  defaultWebPassword: () => apiGet<DefaultWebPassword>("/settings/phones"),
  revealDefaultWebPassword: () => apiGet<RevealedWebPassword>("/settings/phones/web-password"),
  setDefaultWebPassword: (password: string | null) => apiPut<DefaultWebPassword>("/settings/phones", { password }),
  import: (file: File, dryRun: boolean) => {
    const form = new FormData();
    form.append("file", file);
    return apiPost<ImportReport>(`/phones/import?dry_run=${dryRun}`, form);
  },
};

/** 12 lowercase hex digits, or null when the text is not a MAC address (same rule as the API). */
export function normalizeMac(text: string): string | null {
  const value = text.replace(/[\s:.-]/g, "").toLowerCase();
  if (!/^[0-9a-f]{12}$/.test(value) || value === "000000000000" || value === "ffffffffffff") return null;
  if (parseInt(value[1] ?? "0", 16) & 1) return null; // multicast
  return value;
}

/** 00:15:65:AB:CD:EF */
/** For a MAC inside a sentence: in a right-to-left text its groups would change places. */
export function isolatedMac(mac: string): string {
  return `\u2066${formatMac(mac)}\u2069`;
}

export function formatMac(mac: string): string {
  return (mac.match(/../g) ?? []).join(":").toUpperCase();
}

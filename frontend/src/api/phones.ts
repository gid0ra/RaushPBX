import type { ImportReport } from "../components/ImportDialog";
import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export const VENDORS = ["yealink", "grandstream", "cisco-mpp", "cisco-79xx", "generic"] as const;
export type Vendor = (typeof VENDORS)[number];

export type Phone = {
  /** 12 lowercase hex digits. */
  mac: string;
  vendor: Vendor;
  model: string;
  extension: string | null;
  label: string;
  /** Cisco 79xx: firmware load to run; empty = keep the phone's own. */
  firmware: string;
  has_link: boolean;
  fetched_at: string | null;
  fetched_ip: string | null;
  created_at: string;
  updated_at: string;
};

export type PhoneLink = {
  url: string | null;
  file_name: string;
  file_url: string | null;
  fetched_at: string | null;
  fetched_ip: string | null;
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
 * extension registers). */
export type TftpState = {
  server: string | null;
  file_name: string;
  open: boolean;
  expires_in: number | null;
  registration_check: boolean | null;
  fetched_at: string | null;
  fetched_ip: string | null;
  password_length: number | null;
};

export type PhoneInput = {
  vendor: Vendor;
  model: string;
  extension: string | null;
  label: string;
  firmware: string;
};

/** Error codes the phone screens translate (errors.<code>). */
export const PHONE_ERRORS = [
  "phone.invalid_mac",
  "phone.invalid_vendor",
  "phone.invalid_model",
  "phone.invalid_label",
  "phone.invalid_firmware",
  "phone.not_tftp",
  "phone.exists",
  "phone.not_found",
  "phone.unknown_extension",
  "phone.extension_taken",
  "phone.duplicate_in_file",
  "phone.no_extension",
  "phone.no_server_address",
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
  link: (mac: string) => apiGet<PhoneLink>(`/phones/${mac}/provisioning`),
  renewLink: (mac: string) => apiPost<PhoneLink>(`/phones/${mac}/provisioning`),
  revokeLink: (mac: string) => apiDelete(`/phones/${mac}/provisioning`),
  softphoneLink: (number: string) => apiPost<SoftphoneLink>(`/phones/softphone/${number}`),
  tftp: (mac: string) => apiGet<TftpState>(`/phones/${mac}/tftp`),
  openTftp: (mac: string) => apiPost<TftpState>(`/phones/${mac}/tftp`),
  closeTftp: (mac: string) => apiDelete(`/phones/${mac}/tftp`),
  config: (mac: string) => apiGet<{ file_name: string; content: string }>(`/phones/${mac}/config`),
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

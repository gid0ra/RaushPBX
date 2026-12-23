import { apiDelete, apiGet, apiPost } from "./client";

/** A mailbox (an extension with voicemail) and how many messages it has. */
export type Mailbox = { number: string; display_name: string; new: number; old: number };

export type VoicemailMessage = {
  id: string;
  folder: "new" | "old";
  caller_number: string;
  caller_name: string;
  received_at: string;
  duration_seconds: number;
};

/** Error codes the voicemail screens translate (errors.<code>). */
export const VOICEMAIL_ERRORS = [
  "voicemail.not_found",
  "voicemail.message_not_found",
  "voicemail.unavailable",
  "auth.forbidden",
] as const;

const enc = encodeURIComponent;
const base = (number: string) => `/voicemail/${enc(number)}/messages`;

export const voicemailApi = {
  mailboxes: () => apiGet<Mailbox[]>("/voicemail"),
  messages: (number: string) => apiGet<VoicemailMessage[]>(base(number)),
  /** Same-origin URL for <audio>; the API writes each listen to the audit log. */
  audioUrl: (number: string, id: string) => `/api${base(number)}/${enc(id)}/audio`,
  heard: (number: string, id: string) => apiPost<void>(`${base(number)}/${enc(id)}/heard`),
  remove: (number: string, id: string) => apiDelete(`${base(number)}/${enc(id)}`),
};

/** m:ss, e.g. 1:05. */
export function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

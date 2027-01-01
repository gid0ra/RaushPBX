import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "./client";
import { type Destination, destinationComplete } from "./ivr";

export type TrunkType = "registration" | "ip";

export type Trunk = {
  name: string;
  label: string;
  type: TrunkType;
  host: string;
  port: number;
  transport: string;
  username: string | null;
  auth_username: string | null;
  from_user: string | null;
  from_domain: string | null;
  codecs: string[];
  caller_id: string | null;
  max_channels: number | null;
  enabled: boolean;
  has_password: boolean;
  created_at: string;
  updated_at: string;
};

/** Fields the trunk form sends; `password` is left out to keep the stored one. */
export type TrunkInput = {
  label: string;
  type: TrunkType;
  host: string;
  port: number;
  username: string | null;
  auth_username: string | null;
  password?: string;
  from_user: string | null;
  from_domain: string | null;
  codecs: string[];
  caller_id: string | null;
  max_channels: number | null;
  enabled: boolean;
};

export type TrunkState =
  | "registered"
  | "rejected"
  | "not_registered"
  | "reachable"
  | "unreachable"
  | "unknown"
  | "disabled";

export type TrunkStatus = {
  name: string;
  label: string;
  type: TrunkType;
  enabled: boolean;
  state: TrunkState;
  registration: string | null;
  rtt_ms: number | null;
};

export type TrunkStatusList = {
  asterisk_state: "up" | "down" | "unconfigured";
  error: string | null;
  items: TrunkStatus[];
  checked_at: string;
};

export type Pattern = { prefix: string; match: string; prepend: string };

export type OutboundRoute = {
  name: string;
  label: string;
  position: number;
  patterns: Pattern[];
  trunks: string[];
  enabled: boolean;
};

export type OutboundRouteInput = Omit<OutboundRoute, "name">;

export type InboundRoute = {
  did: string;
  label: string;
  destination: Destination;
  /** Office hours; outside them calls go to closed_destination. */
  schedule_id: number | null;
  closed_destination: Destination | null;
  enabled: boolean;
};

export type InboundRouteInput = Omit<InboundRoute, "did">;

export type CallSettings = {
  max_outbound_calls: number | null;
  inbound_default: Destination;
  timezone: string;
  /** An extension in a call gets a second one, unless the extension says otherwise. */
  call_waiting: boolean;
  /** Callers hear why an extension or a full trunk could not be reached. */
  call_messages: boolean;
  /** Prompts of these messages that the chosen voice does not have (read only). */
  call_messages_missing?: string[];
  /** Main switch of the survey after queue calls. */
  survey?: boolean;
  /** Prompts of the survey that the chosen voice does not have (read only). */
  survey_missing?: string[];
};

export const TRUNK_TYPES: TrunkType[] = ["registration", "ip"];
export const PATTERN_FIELDS = ["prefix", "match", "prepend"] as const;
export const CODECS = ["alaw", "ulaw", "g722", "g729", "opus", "gsm"] as const;
export const MAX_CHANNELS = 500;
export const MAX_OUTBOUND_CALLS = 1000;
export const PERMISSIONS = ["internal", "local", "mobile", "national", "international"] as const;
export type Permission = (typeof PERMISSIONS)[number];

/** Error codes the trunk and route screens translate (errors.<code>). */
export const TRUNK_ERRORS = [
  "trunk.exists",
  "trunk.not_found",
  "trunk.invalid_name",
  "trunk.invalid_label",
  "trunk.invalid_host",
  "trunk.invalid_username",
  "trunk.invalid_auth_username",
  "trunk.invalid_from_user",
  "trunk.invalid_password",
  "trunk.invalid_codecs",
  "trunk.invalid_caller_id",
  "trunk.invalid_max_channels",
  "trunk.missing_credentials",
  "route.exists",
  "route.not_found",
  "route.invalid_name",
  "route.invalid_prefix",
  "route.invalid_match",
  "route.invalid_prepend",
  "route.invalid_patterns",
  "route.invalid_trunks",
  "route.unknown_trunk",
  "inbound.exists",
  "inbound.not_found",
  "inbound.invalid_did",
  "inbound.closed_needed",
  "inbound.unknown_schedule",
  "destination.invalid",
  "destination.unknown_extension",
  "destination.unknown_menu",
  "settings.invalid_max_outbound_calls",
  "settings.invalid_timezone",
  "survey.no_voice",
  "auth.forbidden",
] as const;

const enc = encodeURIComponent;

export const trunksApi = {
  list: () => apiGet<Trunk[]>("/trunks"),
  status: () => apiGet<TrunkStatusList>("/status/trunks"),
  create: (body: TrunkInput & { name: string }) => apiPost<Trunk>("/trunks", body),
  update: (name: string, body: Partial<TrunkInput>) => apiPatch<Trunk>(`/trunks/${enc(name)}`, body),
  remove: (name: string) => apiDelete(`/trunks/${enc(name)}`),
  reveal: (name: string) =>
    apiGet<{ name: string; password: string | null }>(`/trunks/${enc(name)}/secret`),
};

export const outboundApi = {
  list: () => apiGet<OutboundRoute[]>("/outbound-routes"),
  create: (body: OutboundRoute) => apiPost<OutboundRoute>("/outbound-routes", body),
  update: (name: string, body: Partial<OutboundRouteInput>) =>
    apiPatch<OutboundRoute>(`/outbound-routes/${enc(name)}`, body),
  remove: (name: string) => apiDelete(`/outbound-routes/${enc(name)}`),
};

export const inboundApi = {
  list: () => apiGet<InboundRoute[]>("/inbound-routes"),
  create: (body: InboundRoute) => apiPost<InboundRoute>("/inbound-routes", body),
  update: (did: string, body: Partial<InboundRouteInput>) =>
    apiPatch<InboundRoute>(`/inbound-routes/${enc(did)}`, body),
  remove: (did: string) => apiDelete(`/inbound-routes/${enc(did)}`),
};

export const callSettingsApi = {
  get: () => apiGet<CallSettings>("/settings/calls"),
  update: (body: Partial<CallSettings>) => apiPut<CallSettings>("/settings/calls", body),
};

/** Client-side checks that mirror the API; the API stays the authority. */
const NAME = /^[a-z][a-z0-9_-]{1,31}$/;
const LABEL_FORBIDDEN = /["<>;\\]/;
const HOST = /^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/;
const SIP_USER = /^[^\s;"'<>\\]{1,64}$/;
const CALLER_ID = /^\+?[0-9]{2,20}$/;
const PREFIX = /^[0-9*#]{0,10}$/;
const MATCH = /^(?:[0-9*#+XZN]|\[[0-9]+(?:-[0-9])?[0-9]*\]){1,40}[.!]?$/;
const PREPEND = /^\+?[0-9]{0,15}$/;
const DID = /^\+?[0-9]{1,31}$/;

export const cleanDid = (value: string) => value.trim().replace(/[\s-]/g, "");

function label(value: string): boolean {
  const v = value.trim();
  return v.length >= 1 && v.length <= 64 && !LABEL_FORBIDDEN.test(v);
}

function intInRange(value: string, max: number): boolean {
  return /^[0-9]+$/.test(value) && Number(value) >= 1 && Number(value) <= max;
}

export function validateTrunk(v: {
  name?: string;
  label: string;
  type: TrunkType;
  host: string;
  port: string;
  username: string;
  auth_username: string;
  from_user: string;
  from_domain: string;
  password: string;
  hasPassword: boolean;
  codecs: string[];
  caller_id: string;
  max_channels: string;
}): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.name !== undefined && !NAME.test(v.name.trim())) e.name = "trunks.form.nameInvalid";
  if (!label(v.label)) e.label = "trunks.form.labelInvalid";
  if (!HOST.test(v.host.trim())) e.host = "trunks.form.hostInvalid";
  if (!intInRange(v.port.trim(), 65535)) e.port = "trunks.form.portInvalid";
  for (const f of ["username", "auth_username", "from_user"] as const) {
    if (v[f].trim() && !SIP_USER.test(v[f].trim())) e[f] = "trunks.form.userInvalid";
  }
  if (v.from_domain.trim() && !HOST.test(v.from_domain.trim())) e.from_domain = "trunks.form.hostInvalid";
  if (v.password && (v.password.length > 128 || /[^\x21-\x7e]|[;"\\]/.test(v.password))) {
    e.password = "trunks.form.passwordInvalid";
  }
  if (v.type === "registration") {
    if (!v.username.trim()) e.username = "trunks.form.credentialsNeeded";
    if (!v.password && !v.hasPassword) e.password = "trunks.form.credentialsNeeded";
  }
  if (v.codecs.length === 0) e.codecs = "trunks.form.codecsNeeded";
  if (v.caller_id.trim() && !CALLER_ID.test(v.caller_id.trim())) e.caller_id = "common.callerIdInvalid";
  if (v.max_channels.trim() && !intInRange(v.max_channels.trim(), MAX_CHANNELS)) {
    e.max_channels = "trunks.form.maxChannelsInvalid";
  }
  return e;
}

export function validateRoute(v: {
  name?: string;
  label: string;
  position: string;
  patterns: Pattern[];
  trunks: string[];
}): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.name !== undefined && !NAME.test(v.name.trim())) e.name = "trunks.form.nameInvalid";
  if (!label(v.label)) e.label = "trunks.form.labelInvalid";
  if (!/^[0-9]+$/.test(v.position.trim()) || Number(v.position) > 10000) {
    e.position = "routes.form.positionInvalid";
  }
  if (v.patterns.length === 0) e.patterns = "routes.form.patternsNeeded";
  v.patterns.forEach((p, i) => {
    if (!PREFIX.test(p.prefix.trim()) || !MATCH.test(p.match.trim()) || !PREPEND.test(p.prepend.trim())) {
      e[`pattern-${i}`] = "routes.form.patternInvalid";
    }
  });
  if (v.trunks.length === 0) e.trunks = "routes.form.trunksNeeded";
  return e;
}

export function validateInbound(v: {
  did?: string;
  label: string;
  destination: Destination;
  schedule: string;
  closed: Destination;
}): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.did !== undefined && !DID.test(cleanDid(v.did))) e.did = "inbound.form.didInvalid";
  if (!label(v.label)) e.label = "trunks.form.labelInvalid";
  if (!destinationComplete(v.destination)) e.destination = "destination.needed";
  if (v.schedule && !destinationComplete(v.closed)) e.closed = "destination.needed";
  return e;
}

export function validateCallerId(value: string): boolean {
  return !value.trim() || CALLER_ID.test(value.trim());
}

export function validateMaxOutbound(value: string): boolean {
  return !value.trim() || intInRange(value.trim(), MAX_OUTBOUND_CALLS);
}

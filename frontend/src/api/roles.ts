import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export type PanelRole = {
  key: string;
  name: string;
  note: string;
  /** admin and operator: they cannot be changed. */
  fixed: boolean;
  permissions: string[];
  users: number;
  /** False for the fixed ones, one's own role, and a role that may do more than oneself. */
  may_change: boolean;
  created_at: string;
  updated_at: string;
};
export type RoleInput = { name: string; note: string; permissions: string[] };
/** `grantable`: what this user may give to others. */
export type RoleList = { roles: PanelRole[]; grantable: string[] };

export const ROLES_KEY = ["roles"];
export const ROLE_ERRORS = [
  "auth.forbidden",
  "auth.confirm_password",
  "role.more_than_own",
  "role.invalid_permission",
  "role.empty",
  "role.invalid_name",
  "role.invalid_note",
  "role.exists",
  "role.fixed",
  "role.own",
  "role.in_use",
  "role.not_found",
] as const;

const at = (key: string) => `/roles/${encodeURIComponent(key)}`;

export const rolesApi = {
  list: () => apiGet<RoleList>("/roles"),
  create: (body: RoleInput) => apiPost<PanelRole>("/roles", body),
  update: (key: string, body: RoleInput) => apiPut<PanelRole>(at(key), body),
  remove: (key: string) => apiDelete(at(key)),
};

export type Level = "none" | "view" | "manage";

/** The sections, in the order of the menu, each with a name of the menu or its own. */
export const SECTIONS = {
  dashboard: "nav.dashboard",
  reports: "nav.reports",
  voicemail: "nav.voicemail",
  extensions: "nav.extensions",
  phones: "nav.phones",
  queues: "nav.queues",
  groups: "nav.ringGroups",
  menus: "nav.menus",
  sounds: "roles.section.sounds",
  hours: "nav.hours",
  trunks: "nav.trunks",
  routes: "nav.routes",
} as const;
export type Section = keyof typeof SECTIONS;
export const SECTION_NAMES = Object.keys(SECTIONS) as Section[];

/** Rights of their own: "change" does not bring them. */
export const SECRETS = ["extensions.secrets", "phones.secrets", "trunks.secrets", "voicemail.listen"] as const;
export const SYSTEM = [
  "settings.view",
  "system.settings",
  "system.network",
  "system.backups",
  "system.update",
  "users.manage",
] as const;

export const levelOf = (permissions: readonly string[], section: Section): Level =>
  permissions.includes(`${section}.manage`) ? "manage" : permissions.includes(`${section}.view`) ? "view" : "none";

const withoutSection = (permissions: readonly string[], section: Section) =>
  permissions.filter((p) => !p.startsWith(`${section}.`));

/** Another level for a section. What needs to see it goes with it. */
export function setLevel(permissions: readonly string[], section: Section, level: Level): string[] {
  if (level === "none") return withoutSection(permissions, section);
  const own = permissions.filter((p) => p !== `${section}.manage` && p !== `${section}.view`);
  return [...own, `${section}.view`, ...(level === "manage" ? [`${section}.manage`] : [])];
}

/** One right on or off, with what it needs (as `complete` in rpbx.permissions). */
export function setRight(permissions: readonly string[], right: string, on: boolean): string[] {
  const others = permissions.filter((p) => p !== right);
  if (!on) return others;
  const section = right.split(".")[0];
  const needs = section === "system" ? "settings.view" : section in SECTIONS ? `${section}.view` : null;
  return [...others, right, ...(needs && !others.includes(needs) ? [needs] : [])];
}

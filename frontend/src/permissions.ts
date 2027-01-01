/** What a page needs, by its path. The menu and the pages' guard both read it; the API decides in the end. */
export const PAGE_PERMISSION = {
  "/": "dashboard.view",
  "/extensions": "extensions.view",
  "/phones": "phones.view",
  "/trunks": "trunks.view",
  "/routes": "routes.view",
  "/menus": "menus.view",
  "/ring-groups": "groups.view",
  "/queues": "queues.view",
  "/voicemail": "voicemail.view",
  "/sounds": "sounds.view",
  "/music": "sounds.view",
  "/hours": "hours.view",
  "/reports": "reports.view",
  "/reports/queues": "reports.view",
  "/reports/extensions": "reports.view",
  "/reports/hours": "reports.view",
  "/reports/trends": "reports.view",
  "/calls": "reports.view",
  "/recordings": "recordings.listen",
  "/system": "system.manage",
  "/system/update": "system.manage",
  "/system/network": "system.manage",
  "/system/backups": "system.manage",
  "/system/calls": "system.manage",
  "/system/prompts": "sounds.manage",
} as const;

export type PagePath = keyof typeof PAGE_PERMISSION;

/** As in the API (rpbx.permissions). A name the panel does not know yet does no harm. */
export type Permission =
  | (typeof PAGE_PERMISSION)[PagePath]
  | "settings.view"
  | `recordings.${"listen" | "download" | "delete"}`
  | `${"extensions" | "phones" | "trunks" | "routes" | "menus" | "groups" | "queues" | "voicemail" | "sounds" | "hours"}.manage`;

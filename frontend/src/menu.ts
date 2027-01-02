import type { PagePath } from "./permissions";

type Page = { to: PagePath; label: string };
/** One menu entry. Pages that belong together share an entry and are switched with tabs. */
export type MenuEntry = {
  label: string;
  /** Under the icon, where the whole label is too long; a part of it. */
  short?: string;
  icon: string;
  pages: Page[];
};

/** The menu. Only what exists is in it; who sees which page is in permissions.ts. */
export const MENU: { label: string; entries: MenuEntry[] }[] = [
  {
    label: "nav.group.calls",
    entries: [
      {
        label: "nav.dashboard",
        icon: "M4 4h7v7H4zM13 4h7v4h-7zM13 11h7v9h-7zM4 14h7v6H4z",
        pages: [{ to: "/", label: "nav.dashboard" }],
      },
      {
        label: "nav.reports",
        icon: "M4 20V10M10 20V4M16 20v-7M22 20H2",
        pages: [
          { to: "/reports", label: "nav.reportSummary" },
          { to: "/reports/queues", label: "nav.queues" },
          { to: "/reports/extensions", label: "nav.extensions" },
          { to: "/reports/hours", label: "nav.reportHours" },
          { to: "/reports/trends", label: "nav.reportTrends" },
          { to: "/calls", label: "nav.calls" },
        ],
      },
      {
        label: "nav.recordings",
        icon: "M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
        pages: [{ to: "/recordings", label: "nav.recordings" }],
      },
      {
        label: "nav.voicemail",
        icon: "M6 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM6 15h12",
        pages: [{ to: "/voicemail", label: "nav.voicemail" }],
      },
    ],
  },
  {
    label: "nav.group.center",
    entries: [
      {
        label: "nav.extensionsPhones",
        short: "nav.extensions",
        icon: "M4 5h5l2 5-3 2a11 11 0 0 0 5 5l2-3 5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 2 7a2 2 0 0 1 2-2z",
        pages: [
          { to: "/extensions", label: "nav.extensions" },
          { to: "/phones", label: "nav.phones" },
        ],
      },
      {
        label: "nav.queuesGroups",
        short: "nav.queues",
        icon: "M4 6h16M4 12h16M4 18h10",
        pages: [
          { to: "/queues", label: "nav.queues" },
          { to: "/ring-groups", label: "nav.ringGroups" },
        ],
      },
      {
        label: "nav.menusSounds",
        short: "nav.short.menus",
        icon: "M12 3v5M12 8H6v4M12 8h6v4M4 12h4v4H4zM16 12h4v4h-4zM10 12h4v4h-4z",
        pages: [
          { to: "/menus", label: "nav.menus" },
          { to: "/sounds", label: "nav.sounds" },
          { to: "/music", label: "nav.music" },
          { to: "/hours", label: "nav.hours" },
        ],
      },
      {
        label: "nav.trunksRoutes",
        short: "nav.short.lines",
        icon: "M4 7h13l-3-3M20 17H7l3 3",
        pages: [
          { to: "/trunks", label: "nav.trunks" },
          { to: "/routes", label: "nav.routes" },
        ],
      },
    ],
  },
  {
    label: "nav.group.admin",
    entries: [
      {
        label: "nav.system",
        icon: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM12 2v4M12 18v4M2 12h4M18 12h4",
        pages: [
          { to: "/system", label: "nav.systemStatus" },
          { to: "/system/update", label: "system.update.title" },
          { to: "/system/network", label: "nav.systemNetwork" },
          { to: "/system/backups", label: "system.backup.title" },
          { to: "/system/calls", label: "nav.systemCalls" },
          { to: "/system/prompts", label: "nav.systemPrompts" },
          { to: "/system/users", label: "users.title" },
          { to: "/system/roles", label: "roles.title" },
        ],
      },
    ],
  },
];

/** The menu for one user: entries without a page this user may open are left out. */
export function menuFor(may: (page: PagePath) => boolean): typeof MENU {
  return MENU.map((group) => ({
    ...group,
    entries: group.entries
      .map((entry) => ({ ...entry, pages: entry.pages.filter((page) => may(page.to)) }))
      .filter((entry) => entry.pages.length > 0),
  })).filter((group) => group.entries.length > 0);
}

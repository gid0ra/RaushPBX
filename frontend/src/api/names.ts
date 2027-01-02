import { useQuery } from "@tanstack/react-query";

import { apiGet } from "./client";

export type ExtensionName = {
  number: string;
  display_name: string;
  enabled: boolean;
  voicemail: boolean;
  /** Only chosen people may call it: it cannot be in a queue. */
  limited?: boolean;
};
export type NumberName = { number: string; name: string };
export type TrunkName = { name: string; label: string };
export type ScheduleName = { id: number; name: string };
export type SoundName = { id: number; label: string; duration_ms: number | null };

export type Names = {
  extensions: ExtensionName[];
  menus: NumberName[];
  groups: NumberName[];
  queues: NumberName[];
  trunks: TrunkName[];
  schedules: ScheduleName[];
  sounds: SoundName[];
};

export const NAMES_KEY = ["names"];

/** What a page shows or offers from the other sections. Their own lists need the right to see that
 * section; the names do not. */
export function useNameList<K extends keyof Names>(kind: K, enabled = true) {
  return useQuery({
    queryKey: NAMES_KEY,
    queryFn: () => apiGet<Names>("/names"),
    select: (names) => names[kind],
    enabled,
  });
}

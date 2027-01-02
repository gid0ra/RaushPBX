/** Who may call an extension (rpbx.callers). No rule = everybody. */

/** Where a caller who may not call goes: another extension, the extension's own voicemail, or an
 * announcement (the id of a sound; without one the standard message). */
export type CallerPlace = { type: "extension" | "voicemail" | "announcement"; target?: string | null };

export type Callers = {
  extensions: string[];
  /** Ring groups: their members of the moment. */
  groups: string[];
  other: CallerPlace;
  /** Calls from outside; null = the same place as everybody else. */
  outside: CallerPlace | { type: "allow" } | null;
};

export const PLACES = ["extension", "voicemail", "announcement"] as const;

export const CALLER_ERRORS = [
  "callers.invalid",
  "callers.no_voicemail",
  "callers.unknown_sound",
  "callers.place_self",
  "callers.in_queue",
  "callers.voicemail_needed",
  "destination.unknown_extension",
  "destination.unknown_group",
] as const;

/** Translation key of what is missing; the API checks the rest. */
export function callersError(rule: Callers | null): string | undefined {
  const open = [rule?.other, rule?.outside].some((p) => p?.type === "extension" && !p.target);
  return open ? "destination.needed" : undefined;
}

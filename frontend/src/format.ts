const GB = 1024 ** 3;

let zone: string | undefined;

/** The PBX's time zone comes with the signed-in user (auth.tsx). Every time in the panel is shown in
 * it, whatever the time zone of the browser; only before the sign-in it is the browser's. */
export function setPbxZone(name: string | undefined): void {
  try {
    new Intl.DateTimeFormat("en", { timeZone: name });
    zone = name;
  } catch {
    zone = undefined; // an old browser that does not know it
  }
}

export const pbxZone = (): string => zone ?? (Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");

/** A moment in the PBX's time zone (Shamsi in Persian). */
export function formatTime(value: string | number, language: string, options: Intl.DateTimeFormatOptions = {}): string {
  const text = new Date(value).toLocaleString(language, { ...options, timeZone: zone });
  return language === "fa" ? text.replace(", ", "، ") : text;
}

/** The day it is at the PBX, as YYYY-MM-DD. */
export function pbxToday(now = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-u-ca-gregory-nu-latn", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone: zone,
  }).formatToParts(now);
  const part = (type: string) => parts.find((p) => p.type === type)?.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** Bytes as a number of GB, without the unit. */
export function formatGb(bytes: number, language: string): string {
  return (bytes / GB).toLocaleString(language, { maximumFractionDigits: 1 });
}

const persian = (options: Intl.DateTimeFormatOptions) => {
  const f = new Intl.DateTimeFormat("fa-IR-u-ca-persian", { ...options, timeZone: "UTC" });
  return (iso: string) => f.format(new Date(`${iso}T00:00:00Z`));
};
const dayName = persian({ weekday: "long" });
const dayNumber = persian({ day: "numeric" });
const monthName = persian({ month: "long" });
const yearNumber = persian({ year: "numeric" });

/** Month and year of a Shamsi date. Put together here: Intl's order is not the one people read. */
export const shamsiMonth = (iso: string) => `${monthName(iso)} ${yearNumber(iso)}`;
export const shamsiDate = (iso: string) => `${dayName(iso)} ${dayNumber(iso)} ${shamsiMonth(iso)}`;

/** A day (YYYY-MM-DD) in words: Shamsi in Persian. */
export function longDate(iso: string, language: string): string {
  if (language === "fa") return shamsiDate(iso);
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString(language, {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** Keeps a name or number in its own order inside a sentence of the other direction. */
export const isolate = (text: string) => `\u2068${text}\u2069`;

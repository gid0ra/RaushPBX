const GB = 1024 ** 3;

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

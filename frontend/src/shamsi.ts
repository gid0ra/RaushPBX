/** The Persian (Solar Hijri) calendar for date fields. The API and the state keep ISO dates (YYYY-MM-DD). */
export type Shamsi = { year: number; month: number; day: number };

const DAY_MS = 86_400_000;
const PARTS = new Intl.DateTimeFormat("en-u-ca-persian-nu-latn", {
  year: "numeric",
  month: "numeric",
  day: "numeric",
  timeZone: "UTC",
});

const isoOf = (ms: number) => new Date(ms).toISOString().slice(0, 10);

export function toShamsi(iso: string): Shamsi | null {
  const date = new Date(`${iso}T00:00:00Z`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso) || Number.isNaN(date.getTime())) return null;
  const part = Object.fromEntries(PARTS.formatToParts(date).map((p) => [p.type, parseInt(p.value, 10)]));
  return { year: part.year, month: part.month, day: part.day };
}

/** The ISO date, or null when the day does not exist (such as 30 Esfand outside a leap year). */
export function fromShamsi({ year, month, day }: Shamsi): string | null {
  if (year < 1200 || year > 1600 || month < 1 || month > 12 || day < 1 || day > 31) return null;
  const inYear = month <= 7 ? (month - 1) * 31 : 186 + (month - 7) * 30;
  // Nowruz is 20, 21 or 22 March: take the day in the middle and try its neighbours.
  const near = Date.UTC(year + 621, 2, 21) + (inYear + day - 1) * DAY_MS;
  for (const shift of [0, -1, 1]) {
    const iso = isoOf(near + shift * DAY_MS);
    const s = toShamsi(iso);
    if (s?.year === year && s.month === month && s.day === day) return iso;
  }
  return null;
}

export function monthLength(year: number, month: number): number {
  if (month <= 6) return 31;
  if (month <= 11) return 30;
  return fromShamsi({ year, month: 12, day: 30 }) ? 30 : 29;
}

export function addMonths({ year, month, day }: Shamsi, months: number): Shamsi {
  const n = year * 12 + month - 1 + months;
  const to = { year: Math.floor(n / 12), month: (n % 12) + 1 };
  return { ...to, day: Math.min(day, monthLength(to.year, to.month)) };
}

export function addDays(iso: string, days: number): string {
  return isoOf(Date.parse(`${iso}T00:00:00Z`) + days * DAY_MS);
}

/** A typed date such as 1405/10/8, also with Persian or Arabic digits. */
export function parseShamsi(text: string): string | null {
  const latin = text
    .replace(/[۰-۹]/g, (c) => String(c.charCodeAt(0) - 0x06f0))
    .replace(/[٠-٩]/g, (c) => String(c.charCodeAt(0) - 0x0660));
  const m = /^\s*(\d{4})\s*[/\-.\s]\s*(\d{1,2})\s*[/\-.\s]\s*(\d{1,2})\s*$/.exec(latin);
  return m && fromShamsi({ year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) });
}

/** 0 = Saturday, the first day of the Persian week. */
export function weekday(iso: string): number {
  return (new Date(`${iso}T00:00:00Z`).getUTCDay() + 1) % 7;
}

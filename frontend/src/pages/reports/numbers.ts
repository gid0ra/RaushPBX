import { useTranslation } from "react-i18next";

import { toShamsi } from "../../shamsi";

/** Numbers and days as the language writes them. */
export function useNumbers() {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  const num = (n: number) => n.toLocaleString(language);
  /** A share of a whole; nothing when there is no whole. */
  const percent = (part: number, whole: number) =>
    whole ? (part / whole).toLocaleString(language, { style: "percent", maximumFractionDigits: 0 }) : "–";
  /** Seconds as 1:05 or 1:02:05. */
  const time = (seconds: number | null) => {
    if (seconds === null) return "–";
    const two = (n: number) => n.toLocaleString(language, { minimumIntegerDigits: 2 });
    const [h, m, s] = [Math.floor(seconds / 3600), Math.floor((seconds % 3600) / 60), seconds % 60];
    return h ? `${num(h)}:${two(m)}:${two(s)}` : `${num(m)}:${two(s)}`;
  };
  /** "3 h 20 min" for sums, where seconds say little. */
  const hours = (seconds: number) =>
    seconds < 3600
      ? t("reports.minutes", { m: num(Math.round(seconds / 60)) })
      : t("reports.hoursMinutes", {
          h: num(Math.floor(seconds / 3600)),
          m: num(Math.floor((seconds % 3600) / 60)),
        });
  const locale = language === "fa" ? "fa-IR-u-ca-persian" : language;
  const day = (iso: string, options: Intl.DateTimeFormatOptions = { day: "numeric", month: "long", year: "numeric" }) => {
    if (language !== "fa") return new Date(`${iso}T00:00:00Z`).toLocaleDateString(locale, { ...options, timeZone: "UTC" });
    // Put together here: Intl's order for Shamsi dates is not the one people read.
    const part = (o: Intl.DateTimeFormatOptions) =>
      new Date(`${iso}T00:00:00Z`).toLocaleDateString(locale, { ...o, timeZone: "UTC" });
    return [
      options.weekday && part({ weekday: options.weekday }),
      part({ day: "numeric" }),
      part({ month: "long" }),
      options.year && toShamsi(iso)?.year.toLocaleString(language, { useGrouping: false }),
    ]
      .filter(Boolean)
      .join(" ");
  };
  const dayOfMonth = (iso: string) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString(locale, { day: "numeric", timeZone: "UTC" });
  return { num, percent, time, hours, day, dayOfMonth };
}

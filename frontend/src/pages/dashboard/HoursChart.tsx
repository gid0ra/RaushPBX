import { useTranslation } from "react-i18next";

import type { HourCount, Today } from "../../api/status";
import { Panel } from "./parts";

const HEIGHT = 176;
/** Working hours are always shown, so a quiet morning does not look like a full chart. */
const FROM = 8;
const TO = 17;

const SERIES = ["missed", "other", "answered"] as const;
type Series = (typeof SERIES)[number];

/** Missed calls are striped as well: the two colours look alike to some colour-blind people. */
const FILL: Record<Series, string> = {
  missed: "bg-chart3 chart-stripes",
  other: "bg-off",
  answered: "bg-chart1",
};

const count = (h: HourCount, s: Series) =>
  s === "answered" ? h.answered : s === "missed" ? h.inbound_missed : h.total - h.answered - h.inbound_missed;

/** Every hour from the first to the last with calls, and at least the working hours. */
export function hoursToShow(hours: HourCount[]): HourCount[] {
  const from = Math.min(FROM, ...hours.map((h) => h.hour));
  const to = Math.max(TO, ...hours.map((h) => h.hour));
  return Array.from(
    { length: to - from + 1 },
    (_, i) =>
      hours.find((h) => h.hour === from + i) ?? { hour: from + i, total: 0, answered: 0, inbound_missed: 0 },
  );
}

export function HoursChart({ today }: { today: Today }) {
  const { t, i18n } = useTranslation();
  const num = (n: number) => n.toLocaleString(i18n.language);
  const hours = hoursToShow(today.hours);
  const most = Math.max(1, ...hours.map((h) => h.total));
  const series = [...SERIES].reverse().filter((s) => s !== "other" || hours.some((h) => count(h, s) > 0));
  const dense = hours.length > 14;

  return (
    <Panel
      testId="hours"
      title={t("dashboard.hours")}
      className="lg:col-span-3"
      side={
        <ul className="flex flex-wrap gap-x-4 text-[0.8125rem] text-ink2">
          {series.map((s) => (
            <li key={s} className="flex items-center gap-1.5">
              <span aria-hidden="true" className={`size-2.5 rounded-xs ${FILL[s]}`} />
              {t(`dashboard.hours.${s}`)}
            </li>
          ))}
        </ul>
      }
    >
      {today.total === 0 && <p className="text-muted">{t("dashboard.hours.none")}</p>}
      <div aria-hidden="true" className="flex items-end gap-1 sm:gap-2">
        {hours.map((h) => (
          <div
            key={h.hour}
            className={`group relative flex min-w-0 flex-1 flex-col items-center rounded-md ${h.total ? "hover:bg-key" : ""}`}
          >
            <span className="text-xs text-ink2">{h.total > 0 ? num(h.total) : ""}</span>
            <div className="flex w-full max-w-6 flex-col gap-0.5 overflow-hidden rounded-t-sm">
              {SERIES.filter((s) => count(h, s) > 0).map((s) => (
                <div key={s} className={FILL[s]} style={{ height: Math.max(3, (count(h, s) / most) * HEIGHT) }} />
              ))}
            </div>
            <span
              className={`w-full border-t border-line pt-1 text-center text-xs ${h.hour === today.hour ? "font-bold text-ink" : "text-muted"}`}
            >
              {dense && h.hour % 3 !== 0 ? "\u00a0" : num(h.hour)}
            </span>
            {h.total > 0 && (
              <div className="pointer-events-none absolute bottom-full z-10 hidden rounded-md border border-line bg-panel px-3 py-2 text-xs whitespace-nowrap shadow-lg group-hover:block">
                <p className="font-semibold">{t("dashboard.hours.at", { hour: num(h.hour), next: num(h.hour + 1) })}</p>
                {series.map((s) => (
                  <p key={s}>{t("dashboard.hours.line", { name: t(`dashboard.hours.${s}`), n: num(count(h, s)) })}</p>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      <table className="sr-only">
        <caption>{t("dashboard.hours")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("dashboard.hours.hour")}</th>
            {series.map((s) => (
              <th key={s} scope="col">
                {t(`dashboard.hours.${s}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {today.hours.map((h) => (
            <tr key={h.hour} data-testid={`hour-${h.hour}`}>
              <th scope="row">{num(h.hour)}</th>
              {series.map((s) => (
                <td key={s}>{num(count(h, s))}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

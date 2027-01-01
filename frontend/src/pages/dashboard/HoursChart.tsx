import { useTranslation } from "react-i18next";

import type { Report } from "../../api/reports";
import type { HourCount, Today } from "../../api/status";
import { Panel } from "./parts";

/** Working hours are always shown, so a quiet morning does not look like a full chart. */
const FROM = 8;
const TO = 17;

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

/** The lines of the scale: at most five, in steps of 1, 2 or 5 (times 10, 100, ...). */
export function scale(most: number): number[] {
  const size = 10 ** Math.max(0, Math.floor(Math.log10(Math.max(1, most))) - 1);
  const step = [1, 2, 5, 10, 20, 50].map((n) => n * size).find((n) => most / n <= 4)!;
  return Array.from({ length: Math.max(1, Math.ceil(most / step)) + 1 }, (_, i) => i * step);
}

type Line = { key: string; label: string; stroke: string; text: string; dashed?: boolean; of: (hour: number) => number };

/**
 * Calls in each hour of today, up to now. With the report of today: incoming and outgoing. Without
 * the right to see reports: all calls and the missed ones.
 */
export function HoursChart({
  today,
  report,
  className,
}: {
  today: Today;
  report: Report | undefined;
  className?: string;
}) {
  const { t, i18n } = useTranslation();
  const num = (n: number) => n.toLocaleString(i18n.language);
  const hours = hoursToShow(today.hours);
  const at = (hour: number) => hours.find((h) => h.hour === hour);
  const way = (hour: number, key: "inbound" | "outbound") =>
    report?.hours.filter((h) => h.hour === hour).reduce((a, h) => a + h[key], 0) ?? 0;

  const missed = { key: "missed", label: t("dashboard.hours.missed"), of: (h: number) => at(h)?.inbound_missed ?? 0 };
  const lines: Line[] = report
    ? [
        { key: "inbound", label: t("calls.direction.inbound"), stroke: "stroke-chart1", text: "text-chart1", of: (h) => way(h, "inbound") },
        { key: "outbound", label: t("calls.direction.outbound"), stroke: "stroke-chart2", text: "text-chart2", dashed: true, of: (h) => way(h, "outbound") },
      ]
    : [
        { key: "total", label: t("dashboard.hours.total"), stroke: "stroke-chart1", text: "text-chart1", of: (h) => at(h)?.total ?? 0 },
        { ...missed, stroke: "stroke-chart3", text: "text-chart3", dashed: true },
      ];
  const facts = [
    ...lines,
    { key: "answered", label: t("dashboard.hours.answered"), of: (h: number) => at(h)?.answered ?? 0 },
    ...(report ? [missed] : []),
  ];

  // What is still to come is not drawn, nor an hour that has just begun: a line down to 0 would say
  // that nobody called.
  const past = hours.filter((h) => h.hour < today.hour || (h.hour === today.hour && h.total > 0));
  const marks = scale(Math.max(1, ...lines.flatMap((l) => past.map((h) => l.of(h.hour)))));
  const top = marks[marks.length - 1];
  const x = (i: number) => ((i + 0.5) / hours.length) * 100;
  const y = (n: number) => 100 - (n / top) * 100;
  const points = (l: Line) => past.map((h, i) => `${x(i).toFixed(2)},${y(l.of(h.hour)).toFixed(2)}`).join(" ");
  const peak = past.reduce((best, h, i) => (lines[0].of(h.hour) > lines[0].of(past[best].hour) ? i : best), 0);
  const peakCalls = past.length ? lines[0].of(past[peak].hour) : 0;
  const dense = hours.length > 14;

  return (
    <Panel
      testId="hours"
      title={t("dashboard.hours")}
      className={className}
      side={
        <ul className="flex flex-wrap gap-x-4 text-[0.8125rem] text-ink2">
          {lines.map((l) => (
            <li key={l.key} className="flex items-center gap-1.5">
              <svg aria-hidden="true" width="22" height="4" className={l.stroke} strokeWidth="3">
                <path d="M0 2h22" strokeDasharray={l.dashed ? "6 4" : undefined} />
              </svg>
              {l.label}
            </li>
          ))}
        </ul>
      }
    >
      {today.total === 0 && <p className="text-muted">{t("dashboard.hours.none")}</p>}
      <div aria-hidden="true" className="grid grid-cols-[auto_1fr] gap-x-2 pt-4">
        <div className="relative h-48 w-6 text-xs text-muted">
          {marks.map((m) => (
            <span key={m} className="absolute end-0 translate-y-1/2" style={{ bottom: `${(m / top) * 100}%` }}>
              {num(m)}
            </span>
          ))}
        </div>
        <div className="relative h-48">
          {marks.map((m) => (
            <span key={m} className="absolute inset-x-0 border-t border-line" style={{ bottom: `${(m / top) * 100}%` }} />
          ))}
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible rtl:-scale-x-100">
            {past.length > 1 && (
              <polygon
                points={`${x(0)},100 ${points(lines[0])} ${x(past.length - 1)},100`}
                className="fill-chart1 opacity-12"
              />
            )}
            {lines.map((l) => (
              <polyline
                key={l.key}
                points={points(l)}
                fill="none"
                className={l.stroke}
                strokeWidth="3"
                strokeLinejoin="round"
                strokeLinecap={l.dashed ? "butt" : "round"}
                strokeDasharray={l.dashed ? "7 6" : undefined}
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>
          {peakCalls > 0 && (
            <div className="absolute flex w-0 justify-center" style={{ insetInlineStart: `${x(peak)}%`, top: `${y(peakCalls)}%` }}>
              <span className="absolute size-3 shrink-0 -translate-y-1/2 rounded-full bg-chart1" />
              <span className="absolute bottom-2 font-semibold">{num(peakCalls)}</span>
            </div>
          )}
          <div className="absolute inset-0 flex">
            {hours.map((h) => (
              <div key={h.hour} className={`group relative flex-1 rounded-md ${h.hour <= today.hour ? "hover:bg-key/50" : ""}`}>
                {h.hour <= today.hour && (
                  <div className="pointer-events-none absolute start-1/2 bottom-full z-10 hidden rounded-md border border-line bg-panel px-3 py-2 text-xs whitespace-nowrap shadow-lg group-hover:block ltr:-translate-x-1/2 rtl:translate-x-1/2">
                    <p className="font-semibold">{t("dashboard.hours.at", { hour: num(h.hour), next: num(h.hour + 1) })}</p>
                    {facts.map((f) => (
                      <p key={f.key}>{t("dashboard.hours.line", { name: f.label, n: num(f.of(h.hour)) })}</p>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
        <span />
        <div className="flex pt-1.5 text-center text-xs">
          {hours.map((h) => (
            <span key={h.hour} className={`flex-1 ${h.hour === today.hour ? "font-bold text-ink" : "text-muted"}`}>
              {dense && h.hour % 3 !== 0 ? "\u00a0" : num(h.hour)}
            </span>
          ))}
        </div>
      </div>
      <table className="sr-only">
        <caption>{t("dashboard.hours")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("dashboard.hours.hour")}</th>
            {facts.map((f) => (
              <th key={f.key} scope="col">
                {f.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {today.hours.map((h) => (
            <tr key={h.hour} data-testid={`hour-${h.hour}`}>
              <th scope="row">{num(h.hour)}</th>
              {facts.map((f) => (
                <td key={f.key}>{num(f.of(h.hour))}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

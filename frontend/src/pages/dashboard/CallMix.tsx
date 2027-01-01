import { useTranslation } from "react-i18next";

import type { Today } from "../../api/status";
import { useNumbers } from "../reports/numbers";
import { Panel } from "./parts";

const RADIUS = 70;
const ROUND = 2 * Math.PI * RADIUS;
const GAP = 3;

/** Dashes along the circle: one piece, or stripes as a second mark besides the colour. */
function dashes(length: number, striped: boolean): string {
  const pieces = striped ? Math.floor(length / 5) : 0;
  const marks = pieces ? Array.from({ length: pieces }, () => [3.5, 1.5]).flat() : [length, 0];
  const used = marks.reduce((a, b) => a + b, 0);
  return [...marks, 0, ROUND - used].map((n) => n.toFixed(2)).join(" ");
}

/** What kinds of calls there were today; the parts add up to all of them. */
export function CallMix({ today, className }: { today: Today; className?: string }) {
  const { t } = useTranslation();
  const { num, percent } = useNumbers();
  const parts = [
    {
      key: "inbound",
      // Of some calls it is not known whether a person answered: then "answered" would say too much.
      label: t(today.unknown ? "dashboard.mix.inboundRest" : "dashboard.mix.inbound"),
      n: today.inbound - today.inbound_missed,
      stroke: "stroke-chart1",
      fill: "bg-chart1",
    },
    { key: "outbound", label: t("calls.direction.outbound"), n: today.outbound, stroke: "stroke-chart2", fill: "bg-chart2" },
    { key: "internal", label: t("calls.direction.internal"), n: today.internal, stroke: "stroke-off", fill: "bg-off" },
    {
      key: "missed",
      label: t("dashboard.hours.missed"),
      n: today.inbound_missed,
      stroke: "stroke-chart3",
      fill: "bg-chart3 chart-stripes",
    },
  ];
  const shown = parts.filter((p) => p.n > 0);
  const gap = shown.length > 1 ? GAP : 0;
  const starts = shown.map((_, i) => shown.slice(0, i).reduce((a, p) => a + (p.n / today.total) * ROUND, 0));
  return (
    <Panel title={t("dashboard.mix")} sub={t("dashboard.mix.sub")} testId="mix" className={className}>
      {today.total === 0 ? (
        <p className="text-muted">{t("dashboard.hours.none")}</p>
      ) : (
        <div className="flex flex-wrap items-center justify-center gap-x-6 gap-y-4">
          <div aria-hidden="true" className="relative w-44 flex-none">
            <svg viewBox="0 0 200 200" className="block w-full -rotate-90">
              {shown.map((p, i) => (
                <circle
                  key={p.key}
                  cx="100"
                  cy="100"
                  r={RADIUS}
                  fill="none"
                  className={p.stroke}
                  strokeWidth="24"
                  strokeDasharray={dashes(Math.max(1, (p.n / today.total) * ROUND - gap), p.key === "missed")}
                  strokeDashoffset={-starts[i]}
                />
              ))}
            </svg>
            <p className="absolute inset-0 flex flex-col items-center justify-center">
              <span className="text-3xl leading-tight font-bold">{num(today.total)}</span>
              <span className="text-[0.8125rem] text-muted">{t("dashboard.mix.calls", { count: today.total })}</span>
            </p>
          </div>
          <ul className="flex-[1_1_11rem] space-y-2.5">
            {parts.map((p) => (
              <li key={p.key} data-testid={`mix-${p.key}`} className="flex items-center gap-2.5">
                <span aria-hidden="true" className={`size-3.5 shrink-0 rounded-sm ${p.fill}`} />
                <span className="flex-1">{p.label}</span>
                <b className="font-semibold">{num(p.n)}</b>
                <span className="w-9 text-end text-muted">{percent(p.n, today.total)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {today.service > 0 && (
        <p className="text-[0.8125rem] text-muted">
          {t("dashboard.callsService", { count: today.service, n: num(today.service) })}
        </p>
      )}
    </Panel>
  );
}

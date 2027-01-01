import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type HourCounts, type Report, REPORT_ERRORS } from "../../api/reports";
import { inputClass } from "../../components/Dialog";
import { ErrorAlert, Field } from "../../components/Form";
import { Calculating } from "../../components/Calculating";
import { Spinner } from "../../components/Spinner";
import { Panel } from "../dashboard/parts";
import { useNumbers } from "./numbers";
import { Columns, ReportHead } from "./parts";
import { callsLink, coverage, type PeriodState, usePeriod } from "./period";
import { allHours } from "./QueueReportPage";
import { SinceNote, useReports } from "./SummaryPage";

const MEASURES = ["inbound", "inbound_missed", "outbound", "total"] as const;
type Measure = (typeof MEASURES)[number];
const FILTER: Record<Measure, Record<string, string>> = {
  inbound: { direction: "inbound" },
  inbound_missed: { lost: "any" },
  outbound: { direction: "outbound" },
  total: {},
};

export function HoursReportPage() {
  const { t } = useTranslation();
  const period = usePeriod();
  const { now } = useReports(period);
  const [measure, setMeasure] = useState<Measure>("inbound");
  return (
    <div className="space-y-4">
      <ReportHead title={t("reports.hoursTitle", { what: t(`reports.measure.${measure}`) })} period={period} since={false}>
        <Field id="report-measure" label={t("reports.measure")}>
          <select
            id="report-measure"
            className={inputClass}
            value={measure}
            onChange={(e) => setMeasure(e.target.value as Measure)}
          >
            {MEASURES.map((m) => (
              <option key={m} value={m}>
                {t(`reports.measure.${m}`)}
              </option>
            ))}
          </select>
        </Field>
      </ReportHead>
      {now.isError && <ErrorAlert error={now.error} known={REPORT_ERRORS} />}
      <Calculating busy={now.isFetching} />
      {now.isPending && <Spinner />}
      {now.data && <Hours report={now.data} period={period} measure={measure} />}
    </div>
  );
}

function Hours({ report, period, measure }: { report: Report; period: PeriodState; measure: Measure }) {
  const { t, i18n } = useTranslation();
  const { num } = useNumbers();
  const { range } = period;
  const known = coverage(range, report.calls_since);
  if (known === "none") return <p className="text-muted">{t("reports.noData")}</p>;

  const hours = allHours(report.hours.map((h) => h.hour));
  const week = i18n.language === "fa" ? [6, 7, 1, 2, 3, 4, 5] : [1, 2, 3, 4, 5, 6, 7];
  // 1 January 2024 was a Monday.
  const weekday = (d: number) =>
    new Date(Date.UTC(2024, 0, d)).toLocaleDateString(i18n.language, { weekday: "long", timeZone: "UTC" });
  const cell = (d: number, hour: number) => report.hours.find((h) => h.weekday === d && h.hour === hour)?.[measure] ?? 0;
  const most = Math.max(1, ...report.hours.map((h) => h[measure]));
  const at = (hour: number, key: keyof HourCounts) =>
    report.hours.filter((h) => h.hour === hour).reduce((a, h) => a + h[key], 0);

  return (
    <>
      {known === "part" && report.calls_since && <SinceNote since={report.calls_since} text="reports.callsSince" />}
      <Panel title={t("reports.week", { what: t(`reports.measure.${measure}`) })} testId="week">
        <div className="overflow-x-auto print:overflow-visible">
          <table className="w-full border-separate border-spacing-0.5 text-center">
            <caption className="sr-only">{t("reports.weekCaption")}</caption>
            <thead>
              <tr>
                <td />
                {hours.map((h) => (
                  <th key={h} scope="col" className="p-1 text-xs font-normal text-muted">
                    {num(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {week.map((d) => (
                <tr key={d}>
                  <th scope="row" className="p-1 text-start font-normal whitespace-nowrap">
                    {weekday(d)}
                  </th>
                  {hours.map((h) => {
                    const n = cell(d, h);
                    return (
                      <td
                        key={h}
                        data-testid={`cell-${d}-${h}`}
                        className="min-w-9 rounded-sm bg-key"
                        // Not more than this share: the number on it stays readable in both themes.
                        style={
                          n
                            ? { background: `color-mix(in srgb, var(--rp-chart1) ${8 + (n / most) * 37}%, var(--rp-panel))` }
                            : undefined
                        }
                      >
                        {n > 0 ? (
                          <Link
                            to={callsLink(range, { ...FILTER[measure], weekday: d, hour: h })}
                            className="block py-2 underline-offset-4 hover:underline"
                          >
                            {num(n)}
                          </Link>
                        ) : (
                          <span className="block py-2 text-muted">{num(0)}</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel title={t("reports.inboundByHour")} testId="by-hour">
        <Columns
          title={t("reports.inboundByHour")}
          first={t("reports.hour")}
          empty={t("reports.noCalls")}
          series={[
            { label: t("reports.answered"), fill: "bg-chart1" },
            { label: t("reports.missed"), fill: "bg-chart3 chart-stripes" },
          ]}
          bars={hours.map((hour) => ({
            key: String(hour),
            tick: num(hour),
            label: t("dashboard.hours.at", { hour: num(hour), next: num(hour + 1) }),
            values: [at(hour, "inbound_answered"), at(hour, "inbound_missed")],
            links: [
              callsLink(range, { direction: "inbound", result: "answered", hour }),
              callsLink(range, { lost: "any", hour }),
            ],
          }))}
        />
      </Panel>
    </>
  );
}

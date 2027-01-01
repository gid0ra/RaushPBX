import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type HourCounts, type Report, REPORT_ERRORS } from "../../api/reports";
import { inputClass } from "../../components/Dialog";
import { ErrorAlert, Field } from "../../components/Form";
import { Calculating } from "../../components/Calculating";
import { Spinner } from "../../components/Spinner";
import { Panel } from "../dashboard/parts";
import { useNumbers } from "./numbers";
import { Columns, ReportHead, WeekMap } from "./parts";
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
  const { t } = useTranslation();
  const { num } = useNumbers();
  const { range } = period;
  const known = coverage(range, report.calls_since);
  if (known === "none") return <p className="text-muted">{t("reports.noData")}</p>;

  const hours = allHours(report.hours.map((h) => h.hour));
  const cell = (d: number, hour: number) => report.hours.find((h) => h.weekday === d && h.hour === hour)?.[measure] ?? 0;
  const at = (hour: number, key: keyof HourCounts) =>
    report.hours.filter((h) => h.hour === hour).reduce((a, h) => a + h[key], 0);

  return (
    <>
      {known === "part" && report.calls_since && <SinceNote since={report.calls_since} text="reports.callsSince" />}
      <Panel title={t("reports.week", { what: t(`reports.measure.${measure}`) })} testId="week">
        <WeekMap
          hours={hours}
          value={cell}
          link={(d, hour) => callsLink(range, { ...FILTER[measure], weekday: d, hour })}
        />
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

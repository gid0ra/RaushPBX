import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type Counts, LOST, type Report, REPORT_ERRORS, reportsApi } from "../../api/reports";
import { ErrorAlert, note } from "../../components/Form";
import { Calculating } from "../../components/Calculating";
import { Spinner } from "../../components/Spinner";
import { pbxToday } from "../../format";
import { Panel } from "../dashboard/parts";
import { useNumbers } from "./numbers";
import { buckets, callsLink, coverage, type PeriodState, usePeriod } from "./period";
import { Columns, Kpi, Kpis, ReportHead, Shares } from "./parts";
import { QueueTable } from "./QueueTable";

/** A long period takes seconds to work out: going from page to page or window to window does not
 * ask again within this time. */
export const KEEP = { staleTime: 60_000, refetchOnWindowFocus: false } as const;

/** The report of the period, and of the period before for comparison. */
export function useReports({ range, before }: PeriodState) {
  const now = useQuery({
    queryKey: ["reports", "calls", range],
    queryFn: ({ signal }) => reportsApi.calls(range, signal),
    placeholderData: keepPreviousData,
    ...KEEP,
  });
  const past = useQuery({
    queryKey: ["reports", "calls", before],
    queryFn: ({ signal }) => reportsApi.calls(before, signal),
    ...KEEP,
  });
  return { now, past };
}

/** Says from which day on calls are stored, when the period begins before it. */
export function SinceNote({ since, text }: { since: string; text: string }) {
  const { t } = useTranslation();
  const { day } = useNumbers();
  return <p className={note.info}>{t(text, { day: day(pbxToday(new Date(since))) })}</p>;
}

/** Of the incoming calls whose result is known. */
export const answerRate = (c: Counts) => [c.inbound_answered, c.inbound_answered + c.inbound_missed] as const;

export function SummaryPage() {
  const { t } = useTranslation();
  const period = usePeriod();
  const { now, past } = useReports(period);
  return (
    <div className="space-y-4">
      <ReportHead title={t("reports.title")} period={period} since={now.data?.calls_since} />
      {now.isError && <ErrorAlert error={now.error} known={REPORT_ERRORS} />}
      <Calculating busy={now.isFetching} />
      {now.isPending && <Spinner />}
      {now.data && <Summary report={now.data} past={past.data} period={period} />}
    </div>
  );
}

function Summary({ report, past, period }: { report: Report; past: Report | undefined; period: PeriodState }) {
  const { t, i18n } = useTranslation();
  const { num, percent, time, barLabel, barTick } = useNumbers();
  const { range, before } = period;
  const known = coverage(range, report.calls_since);
  const queuesKnown = coverage(range, report.queues_since);
  const c = report.totals;
  const q = report.queue_totals;
  // The head of the page says it when nothing can be compared.
  const compared = coverage(before, report.calls_since) === "all";
  // A part of the period before would look like a smaller number: only a whole one is compared.
  const was = <T,>(since: string | null, value: (r: Report) => T): T | null | undefined =>
    past && compared ? (coverage(before, since) === "all" ? value(past) : null) : undefined;
  const calls = (value: (r: Report) => string) => ({
    value: known === "none" ? null : value(report),
    before: was(report.calls_since, value),
  });
  const queue = (value: (r: Report) => string) => ({
    value: queuesKnown === "none" ? null : value(report),
    before: was(report.queues_since, value),
  });
  const firstDay = report.calls_since && pbxToday(new Date(report.calls_since));
  const today = pbxToday();
  const bars = buckets(report.days, i18n.language);
  const byMonth = !!bars[0]?.month;
  const byDay = t(byMonth ? "reports.inboundByMonth" : "reports.inboundByDay");
  const unknown = report.days.some((d) => d.inbound > d.inbound_answered + d.inbound_missed);

  return (
    <>
      {known === "part" && report.calls_since && <SinceNote since={report.calls_since} text="reports.callsSince" />}
      <Kpis>
        <Kpi
          testId="kpi-inbound"
          tone="good"
          title={t("reports.inbound")}
          {...calls((r) => num(r.totals.inbound))}
          to={callsLink(range, { direction: "inbound" })}
        />
        <Kpi
          testId="kpi-rate"
          tone="good"
          title={t("reports.answerRate")}
          {...calls((r) => percent(...answerRate(r.totals)))}
          to={callsLink(range, { direction: "inbound", result: "answered" })}
        />
        <Kpi
          testId="kpi-missed"
          tone="bad"
          title={t("reports.missed")}
          {...calls((r) => num(r.totals.inbound_missed))}
          to={callsLink(range, { lost: "any" })}
        />
        <Kpi testId="kpi-wait" tone="warn" title={t("reports.waitAverage")} {...queue((r) => time(r.queue_totals.wait_average))} />
        <Kpi
          testId="kpi-target"
          tone="info"
          title={t("reports.inTarget", { s: num(report.target) })}
          {...queue((r) => percent(r.queue_totals.in_target, r.queue_totals.answered))}
          to={callsLink(range, { queue: "any", queue_result: "answered", wait_to: report.target })}
          note={queuesKnown === "none" ? undefined : t("reports.ofQueueAnswers", { n: num(q.answered) })}
        />
        <Kpi
          testId="kpi-outbound"
          tone="info"
          title={t("reports.outbound")}
          {...calls((r) => num(r.totals.outbound))}
          to={callsLink(range, { direction: "outbound" })}
        />
      </Kpis>
      <div className="grid gap-4 lg:grid-cols-3 print:grid-cols-1">
        <Panel title={byDay} testId="by-day" className="lg:col-span-2 print:order-last print:col-span-1">
          <Columns
            title={byDay}
            first={t(byMonth ? "reports.month" : "reports.day")}
            empty={t("reports.noCalls")}
            series={[
              { label: t("reports.answered"), fill: "bg-chart1" },
              { label: t("reports.missed"), fill: "bg-chart3 chart-stripes" },
              ...(unknown ? [{ label: t("calls.result.unknown"), fill: "bg-off" }] : []),
            ]}
            bars={bars.map((b, i) => {
              const days = b.days.filter((d) => firstDay && d.date >= firstDay && d.date <= today);
              const sum = (n: (d: (typeof days)[number]) => number) => days.reduce((all, d) => all + n(d), 0);
              return {
                key: b.from,
                tick: barTick(b, i, bars.length),
                label: barLabel(b),
                values: days.length
                  ? [
                      sum((d) => d.inbound_answered),
                      sum((d) => d.inbound_missed),
                      sum((d) => d.inbound - d.inbound_answered - d.inbound_missed),
                    ]
                  : null,
                links: [
                  callsLink(b, { direction: "inbound", result: "answered" }),
                  callsLink(b, { lost: "any" }),
                  callsLink(b, { direction: "inbound", result: "unknown" }),
                ],
              };
            })}
          />
        </Panel>
        <Panel title={t("reports.lost")} testId="lost">
          {known === "none" ? (
            <p className="text-muted">{t("reports.noData")}</p>
          ) : (
            <Shares
              title={t("reports.lost")}
              fill="bg-chart3"
              empty={t("reports.noneLost")}
              rows={LOST.filter((l) => report.lost[l] || l === "queue" || l === "menu" || l === "ring").map((l) => ({
                key: l,
                label: t(`reports.lost.${l}`),
                n: report.lost[l],
                to: callsLink(range, { lost: l }),
              }))}
            />
          )}
          {c.inbound_missed > 0 && <p className="text-[0.8125rem] text-muted">{t("reports.lost.note")}</p>}
        </Panel>
      </div>
      <Panel
        title={t("reports.queues")}
        testId="queues"
        side={
          <Link to={{ pathname: "/reports/queues", search: new URLSearchParams(range).toString() }} className="text-link print:hidden">
            {t("reports.queuesOpen")}
          </Link>
        }
      >
        <QueueTable report={report} range={range} />
      </Panel>
    </>
  );
}

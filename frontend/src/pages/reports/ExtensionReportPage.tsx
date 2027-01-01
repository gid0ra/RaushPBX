import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type ExtensionReport, type Report, REPORT_ERRORS, reportsApi } from "../../api/reports";
import { extensionsApi } from "../../api/extensions";
import { useAuth } from "../../auth";
import { inputClass } from "../../components/Dialog";
import { ErrorAlert, Field } from "../../components/Form";
import { Calculating } from "../../components/Calculating";
import { Spinner } from "../../components/Spinner";
import { pbxToday } from "../../format";
import { Panel } from "../dashboard/parts";
import { useNumbers } from "./numbers";
import { Calls, Columns, Kpi, Kpis, ReportHead, Shares, Table } from "./parts";
import { buckets, callsLink, coverage, type PeriodState, usePeriod } from "./period";
import { KEEP, SinceNote, useReports } from "./SummaryPage";

export function ExtensionReportPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const period = usePeriod();
  const { range, before, number, setNumber } = period;
  const { now } = useReports(period);
  const one = useQuery({
    queryKey: ["reports", "extension", number, range],
    queryFn: ({ signal }) => reportsApi.extension(number, range, signal),
    ...KEEP,
    placeholderData: keepPreviousData,
    enabled: !!number,
  });
  const past = useQuery({
    queryKey: ["reports", "extension", number, before],
    queryFn: ({ signal }) => reportsApi.extension(number, before, signal),
    ...KEEP,
    enabled: !!number,
  });
  // Also extensions without a call can be chosen.
  const all = useQuery({
    queryKey: ["extensions", "all"],
    queryFn: extensionsApi.all,
    enabled: can("extensions.view"),
  });
  const names = new Map([
    ...(now.data?.extensions ?? []).map((e) => [e.number, e.name] as const),
    ...(all.data ?? []).map((e) => [e.number, e.display_name] as const),
  ]);
  if (number && !names.has(number)) names.set(number, "");
  const failed = now.isError ? now : one;
  const name = names.get(number) || (one.data?.number === number ? one.data.name : "");
  const title = !number
    ? t("reports.extensions")
    : name && name !== number
      ? t("reports.extensionNamed", { number, name })
      : t("reports.extensionNumber", { number });

  return (
    <div className="space-y-4">
      <ReportHead title={title} period={period} since={!!number && now.data?.calls_since}>
        <Field id="report-extension" label={t("reports.extension")}>
          <select
            id="report-extension"
            className={inputClass}
            value={number}
            onChange={(e) => setNumber(e.target.value)}
          >
            <option value="">{t("reports.allExtensions")}</option>
            {[...names].sort(([a], [b]) => a.length - b.length || a.localeCompare(b)).map(([n, name]) => (
              <option key={n} value={n}>
                {name && name !== n ? t("reports.named", { name, number: n }) : n}
              </option>
            ))}
          </select>
        </Field>
      </ReportHead>
      {failed.isError && <ErrorAlert error={failed.error} known={REPORT_ERRORS} />}
      <Calculating busy={now.isFetching || one.isFetching} />
      {(now.isPending || (number && one.isPending)) && <Spinner />}
      {!number && now.data && <AllExtensions report={now.data} period={period} names={names} />}
      {number && one.data?.number === number && <OneExtension extension={one.data} past={past.data} period={period} />}
    </div>
  );
}

function AllExtensions({ report, period, names }: { report: Report; period: PeriodState; names: Map<string, string> }) {
  const { t } = useTranslation();
  const { hours } = useNumbers();
  const { range } = period;
  const known = coverage(range, report.calls_since);
  return (
    <Panel title={t("reports.extensions")} testId="extensions">
      {known === "part" && report.calls_since && <SinceNote since={report.calls_since} text="reports.callsSince" />}
      {known === "none" ? (
        <p className="text-muted">{t("reports.noData")}</p>
      ) : report.extensions.length === 0 ? (
        <p className="text-muted">{t("reports.noCalls")}</p>
      ) : (
        <Table
          caption={t("reports.extensions")}
          head={[
            t("reports.extension"),
            t("reports.received"),
            t("reports.missedHere"),
            t("reports.made"),
            t("reports.madeAnswered"),
            t("reports.talk"),
          ]}
        >
          {report.extensions.map((e) => {
            const link = (filter: Record<string, string>) => callsLink(range, { extension: e.number, ...filter });
            const name = e.name || names.get(e.number);
            return (
              <tr key={e.number} className="border-t border-line" data-testid={`extension-${e.number}`}>
                <th scope="row" className="p-2 text-start font-medium">
                  <Link
                    className="text-link underline-offset-4 hover:underline"
                    to={{ search: new URLSearchParams({ ...range, n: e.number }).toString() }}
                  >
                    {name && name !== e.number ? t("reports.named", { name, number: e.number }) : e.number}
                  </Link>
                </th>
                <td className="p-2">
                  <Calls to={link({ role: "received" })} n={e.received} />
                </td>
                <td className="p-2">
                  <Calls to={link({ role: "missed" })} n={e.missed} />
                </td>
                <td className="p-2">
                  <Calls to={link({ role: "made" })} n={e.made} />
                </td>
                <td className="p-2">
                  <Calls to={link({ role: "made", result: "answered" })} n={e.made_answered} />
                </td>
                <td className="p-2">{hours(e.talk)}</td>
              </tr>
            );
          })}
        </Table>
      )}
      <p className="text-[0.8125rem] text-muted">{t("reports.extensionsNote")}</p>
    </Panel>
  );
}

const MADE = [
  { key: "outbound", label: "reports.resultsOutside" },
  { key: "internal", label: "reports.resultsInside" },
] as const;

function OneExtension({
  extension: e,
  past,
  period,
}: {
  extension: ExtensionReport;
  past: ExtensionReport | undefined;
  period: PeriodState;
}) {
  const { t, i18n } = useTranslation();
  const { num, time, hours, barLabel, barTick } = useNumbers();
  const { range, before } = period;
  const known = coverage(range, e.calls_since);
  const link = (filter: Record<string, string> = {}, r = range) =>
    callsLink(r, { extension: e.number, ...filter });
  const kpi = (value: (x: ExtensionReport) => string) => ({
    value: known === "none" ? null : value(e),
    before: past && coverage(before, e.calls_since) === "all" ? value(past) : undefined,
  });
  const firstDay = e.calls_since && pbxToday(new Date(e.calls_since));
  const today = pbxToday();
  const bars = buckets(e.days, i18n.language);
  const byMonth = !!bars[0]?.month;
  const byDay = t(byMonth ? "reports.talkByMonth" : "reports.talkByDay");

  return (
    <>
      {known === "part" && e.calls_since && <SinceNote since={e.calls_since} text="reports.callsSince" />}
      <Kpis>
        <Kpi testId="kpi-received" tone="good" title={t("reports.received")} {...kpi((x) => num(x.received))} to={link({ role: "received" })} />
        <Kpi
          testId="kpi-not-taken"
          tone="info"
          title={t("reports.notTaken")}
          {...kpi((x) => num(x.not_taken))}
          to={link({ role: "not-taken" })}
        />
        <Kpi testId="kpi-missed" tone="bad" title={t("reports.missedHere")} {...kpi((x) => num(x.missed))} to={link({ role: "missed" })} />
        <Kpi
          testId="kpi-made"
          tone="info"
          title={t("reports.made")}
          {...kpi((x) => num(x.made))}
          to={link({ role: "made" })}
          note={known === "none" ? undefined : t("reports.madeOf", { n: num(e.made_answered) })}
        />
        <Kpi testId="kpi-talk" tone="warn" title={t("reports.talk")} {...kpi((x) => hours(x.talk))} />
        <Kpi testId="kpi-talk-average" tone="warn" title={t("reports.talkAverage")} {...kpi((x) => time(x.talk_average))} />
      </Kpis>
      <div className="flex flex-col gap-4">
      <Panel title={byDay} testId="talk-days" className="print:order-last">
        <Columns
          title={byDay}
          first={t(byMonth ? "reports.month" : "reports.day")}
          empty={t("reports.noCalls")}
          format={time}
          series={[{ label: t("reports.talk"), fill: "bg-chart1" }]}
          bars={bars.map((b, i) => {
            const days = b.days.filter((d) => firstDay && d.date >= firstDay && d.date <= today);
            return {
              key: b.from,
              tick: barTick(b, i, bars.length),
              label: barLabel(b),
              values: days.length ? [days.reduce((all, d) => all + d.talk, 0)] : null,
            };
          })}
        />
      </Panel>
      {known !== "none" && (
        <div className="grid gap-4 lg:grid-cols-3 print:grid-cols-3">
          <Panel title={t("reports.sources")} testId="sources">
            <Shares
              title={t("reports.sources")}
              fill="bg-chart1"
              empty={t("reports.noCalls")}
              rows={e.sources.map((s) => ({
                key: s.number || "direct",
                label: s.number
                  ? s.name
                    ? t("reports.named", { name: s.name, number: s.number })
                    : s.number
                  : t("reports.direct"),
                n: s.count,
                to: link({ role: "received", via: s.number || "direct" }),
              }))}
            />
          </Panel>
          {MADE.map((m) => ({ ...m, rows: e.results.filter((r) => r.direction === m.key) }))
            .map((m) => ({ ...m, title: t(m.label, { n: num(m.rows.reduce((a, r) => a + r.count, 0)) }) }))
            .map((p) => (
            <Panel key={p.key} title={p.title} testId={`results-${p.key}`}>
              <Shares
                title={p.title}
                fill="bg-chart2"
                empty={t("reports.noCalls")}
                rows={p.rows.map((r) => ({
                  key: r.result,
                  label: t(`calls.result.${r.result}`),
                  n: r.count,
                  to: link({ role: "made", direction: p.key, result: r.result }),
                }))}
              />
            </Panel>
          ))}
        </div>
      )}
      </div>
      <p className="print:hidden">
        <Link to={link()} className="text-link">
          {t("reports.extensionCalls")}
        </Link>
      </p>
    </>
  );
}

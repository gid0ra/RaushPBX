import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { type QueueNumbers, type QueueReport, REPORT_ERRORS, reportsApi } from "../../api/reports";
import { useAuth } from "../../auth";
import { btn, inputClass } from "../../components/Dialog";
import { ErrorAlert, Field } from "../../components/Form";
import { Calculating } from "../../components/Calculating";
import { Spinner } from "../../components/Spinner";
import { Panel } from "../dashboard/parts";
import { useNumbers } from "./numbers";
import { Calls, Columns, Kpi, Kpis, NONE, ReportHead, Table } from "./parts";
import { callsLink, coverage, type PeriodState, usePeriod } from "./period";
import { QueueTable } from "./QueueTable";
import { KEEP, SinceNote, useReports } from "./SummaryPage";

export function QueueReportPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const mayChange = can("system.manage");
  const period = usePeriod();
  const { range, before, number, setNumber } = period;
  const { now } = useReports(period);
  const one = useQuery({
    queryKey: ["reports", "queue", number, range],
    queryFn: ({ signal }) => reportsApi.queue(number, range, signal),
    ...KEEP,
    placeholderData: keepPreviousData,
    enabled: !!number,
  });
  const past = useQuery({
    queryKey: ["reports", "queue", number, before],
    queryFn: ({ signal }) => reportsApi.queue(number, before, signal),
    ...KEEP,
    enabled: !!number,
  });
  const queues = now.data?.queues ?? [];
  const failed = now.isError ? now : one;
  const name = [one.data, ...queues].find((q) => q?.number === number)?.name;
  const title = !number
    ? t("reports.queues")
    : name && name !== number
      ? t("reports.queueNamed", { number, name })
      : t("reports.queueNumber", { number });

  return (
    <div className="space-y-4">
      <ReportHead title={title} period={period} since={!!number && now.data?.queues_since}>
        <Field id="report-queue" label={t("reports.queue")}>
          <select id="report-queue" className={inputClass} value={number} onChange={(e) => setNumber(e.target.value)}>
            <option value="">{t("reports.allQueues")}</option>
            {number && !queues.some((q) => q.number === number) && <option value={number}>{number}</option>}
            {queues.map((q) => (
              <option key={q.number} value={q.number}>
                {q.name ? t("reports.named", { name: q.name, number: q.number }) : q.number}
              </option>
            ))}
          </select>
        </Field>
      </ReportHead>
      {failed.isError && <ErrorAlert error={failed.error} known={REPORT_ERRORS} />}
      <Calculating busy={now.isFetching || one.isFetching} />
      {(now.isPending || (number && one.isPending)) && <Spinner />}
      {!number && now.data && (
        <Panel title={t("reports.queues")} testId="queues">
          <QueueTable report={now.data} range={range} />
        </Panel>
      )}
      {number && one.data?.number === number && <OneQueue queue={one.data} past={past.data} period={period} />}
      {now.data && mayChange && <Target key={now.data.target} seconds={now.data.target} />}
    </div>
  );
}

const OTHER_ENDS = ["left", "refused", "unfinished"] as const;

function OneQueue({ queue, past, period }: { queue: QueueReport; past: QueueReport | undefined; period: PeriodState }) {
  const { t } = useTranslation();
  const { num, percent, time, hours } = useNumbers();
  const { range, before } = period;
  const known = coverage(range, queue.queues_since);
  const q = queue.totals;
  const link = (filter: Record<string, string | number> = {}) => callsLink(range, { queue: queue.number, ...filter });
  const kpi = (value: (n: QueueNumbers) => string) => ({
    value: known === "none" ? null : value(q),
    before: past && coverage(before, queue.queues_since) === "all" ? value(past.totals) : undefined,
  });
  const lost = (n: QueueNumbers) => n.abandoned;
  const outcomes = [
    { key: "answered", label: t("reports.answered"), fill: "bg-chart1" },
    { key: "abandoned", label: t("reports.abandoned"), fill: "bg-chart3 chart-stripes" },
    { key: "left", label: t("reports.left"), fill: "bg-off" },
  ] as const;
  const shown = outcomes.filter((o) => o.key !== "left" || q.left > 0);
  const wait = (start: number, end: number | null) =>
    end === null ? t("reports.waitOver", { from: num(start) }) : t("reports.waitRange", { from: num(start), to: num(end) });

  return (
    <>
      {known === "part" && queue.queues_since && (
        <SinceNote since={queue.queues_since} text="reports.queuesSince" />
      )}
      <Kpis>
        <Kpi testId="kpi-entered" tone="good" title={t("reports.entered")} {...kpi((n) => num(n.entered))} to={link()} />
        <Kpi
          testId="kpi-answered"
          tone="good"
          title={t("reports.answered")}
          {...kpi((n) => percent(n.answered, n.entered))}
          to={link({ queue_result: "answered" })}
          note={t("reports.callsN", { n: num(q.answered) })}
        />
        <Kpi
          testId="kpi-abandoned"
          tone="bad"
          title={t("reports.abandoned")}
          {...kpi((n) => percent(lost(n), n.entered))}
          to={link({ queue_result: "abandoned" })}
          note={t("reports.callsN", { n: num(q.abandoned) })}
        />
        <Kpi testId="kpi-wait" tone="warn" title={t("reports.waitAverage")} {...kpi((n) => time(n.wait_average))} />
        <Kpi
          testId="kpi-longest"
          tone="warn"
          title={t("reports.waitLongest")}
          {...kpi((n) => time(n.wait_longest))}
          to={q.wait_longest === null ? undefined : link({ wait_from: q.wait_longest })}
        />
        <Kpi
          testId="kpi-target"
          tone="info"
          title={t("reports.inTarget", { s: num(queue.target) })}
          {...kpi((n) => percent(n.in_target, n.answered))}
          to={link({ queue_result: "answered", wait_to: queue.target })}
        />
      </Kpis>
      {q.refused + q.left + q.unfinished > 0 && (
        <p className="flex flex-wrap gap-x-5 gap-y-1">
          {OTHER_ENDS.map(
            (k) =>
              q[k] > 0 && (
                <span key={k}>
                  {t(`reports.${k}`)}: <Calls to={link({ queue_result: k })} n={q[k]} />
                </span>
              ),
          )}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2 print:grid-cols-1">
        <Panel title={t("reports.queueHours")} testId="queue-hours">
          <Columns
            title={t("reports.queueHours")}
            first={t("reports.hour")}
            empty={t("reports.noQueueCalls")}
            series={[...shown]}
            bars={allHours(queue.hours.map((h) => h.hour)).map((hour) => {
              const h = queue.hours.find((x) => x.hour === hour);
              return {
                key: String(hour),
                tick: num(hour),
                label: t("dashboard.hours.at", { hour: num(hour), next: num(hour + 1) }),
                values: known === "none" ? null : shown.map((o) => h?.[o.key] ?? 0),
                links: shown.map((o) => link({ hour, queue_result: o.key })),
              };
            })}
          />
        </Panel>
        <Panel title={t("reports.waits")} testId="waits">
          <Columns
            title={t("reports.waits")}
            first={t("reports.waited")}
            empty={t("reports.noQueueCalls")}
            series={[...shown]}
            bars={queue.waits.map((w) => ({
              key: `w${w.start}`,
              tick: wait(w.start, w.end),
              label: t("reports.seconds", { range: wait(w.start, w.end) }),
              values: known === "none" ? null : shown.map((o) => w[o.key]),
              links: shown.map((o) =>
                link({ queue_result: o.key, wait_from: w.start, ...(w.end === null ? {} : { wait_to: w.end }) }),
              ),
            }))}
          />
        </Panel>
      </div>
      <Panel title={t("reports.members")} testId="members">
        {known === "none" ? (
          <p className="text-muted">{t("reports.noData")}</p>
        ) : queue.members.length === 0 ? (
          <p className="text-muted">{t("reports.noQueueCalls")}</p>
        ) : (
          <Table
            caption={t("reports.members")}
            head={[
              t("reports.member"),
              t("reports.answered"),
              t("reports.notPickedUp"),
              t("reports.talkAverage"),
              t("reports.talk"),
            ]}
          >
            {queue.members.map((m) => (
              <tr key={m.number} className="border-t border-line" data-testid={`member-${m.number}`}>
                <th scope="row" className="p-2 text-start font-medium">
                  {m.name && m.name !== m.number ? t("reports.named", { name: m.name, number: m.number }) : m.number}
                </th>
                <td className="p-2">
                  <Calls to={link({ member: m.number })} n={m.answered} />{" "}
                  <span className="text-muted">({percent(m.answered, q.answered)})</span>
                </td>
                <td className="p-2">
                  <Calls to={link({ member: m.number, member_result: "not-picked-up" })} n={m.not_picked_up} />
                </td>
                <td className="p-2">{m.answered ? time(Math.round(m.talk / m.answered)) : NONE}</td>
                <td className="p-2">{hours(m.talk)}</td>
              </tr>
            ))}
          </Table>
        )}
        <p className="text-[0.8125rem] text-muted">{t("reports.membersNote")}</p>
      </Panel>
    </>
  );
}

/** Every hour between the first and the last with calls. */
export function allHours(used: number[], from = 8, to = 17): number[] {
  const [first, last] = [Math.min(from, ...used), Math.max(to, ...used)];
  return Array.from({ length: last - first + 1 }, (_, i) => first + i);
}

/** Admins set how many seconds of waiting are still good. */
function Target({ seconds }: { seconds: number }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [text, setText] = useState(String(seconds));
  const value = /^\d{1,3}$/.test(text.trim()) ? Number(text) : 0;
  const good = value >= 5 && value <= 600;
  const save = useMutation({
    mutationFn: () => reportsApi.saveTarget(value),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["reports"] }),
  });
  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (good) save.mutate();
  }
  return (
    <form onSubmit={onSubmit} className="space-y-1 print:hidden">
      <Field
        id="report-target"
        label={t("reports.target")}
        error={good ? undefined : "errors.report.invalid_target"}
        help={t("reports.targetHelp")}
      >
        <span className="flex gap-3">
          <input
            id="report-target"
            className={`${inputClass} max-w-28`}
            dir="ltr"
            inputMode="numeric"
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-invalid={!good}
            aria-describedby={good ? "report-target-help" : "report-target-error"}
          />
          <button type="submit" className={btn.secondary} disabled={!good || value === seconds || save.isPending}>
            {t("common.save")}
          </button>
        </span>
      </Field>
      {save.isError && <ErrorAlert error={save.error} known={REPORT_ERRORS} />}
    </form>
  );
}

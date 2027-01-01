import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { REPORT_ERRORS, reportsApi, type Scale, SCALES, type TrendMember, type Trends } from "../../api/reports";
import { Calculating } from "../../components/Calculating";
import { ErrorAlert } from "../../components/Form";
import { Segments } from "../../components/Segments";
import { Spinner } from "../../components/Spinner";
import { isolate, pbxToday } from "../../format";
import { Panel } from "../dashboard/parts";
import { useNumbers } from "./numbers";
import { Calls, Columns, NONE, QueueField, ReportHead, Table, WeekMap } from "./parts";
import { buckets, callsLink, coverage, dayCount, type PeriodState, usePeriod } from "./period";
import { allHours } from "./QueueReportPage";
import { RateLine } from "./RateLine";
import { Satisfaction } from "./Satisfaction";
import { KEEP, SinceNote } from "./SummaryPage";

/** With fewer answered calls, one late answer would make a day the weakest. */
const ENOUGH = 10;

export function TrendsPage() {
  const { t } = useTranslation();
  const period = usePeriod();
  const { range, before, number, setNumber } = period;
  const now = useQuery({
    queryKey: ["reports", "trends", number, range],
    queryFn: ({ signal }) => reportsApi.trends(number, range, signal),
    ...KEEP,
    placeholderData: keepPreviousData,
  });
  const past = useQuery({
    queryKey: ["reports", "trends", number, before],
    queryFn: ({ signal }) => reportsApi.trends(number, before, signal),
    ...KEEP,
  });
  const data = now.data;
  const since = data && (number ? data.queues_since : data.calls_since);
  const name = data?.queues.find((q) => q.number === number)?.name;
  const queue = name ? t("reports.named", { number, name }) : number;
  return (
    <div className="space-y-4">
      <ReportHead
        title={number ? t("reports.trendsOf", { queue }) : t("reports.trends")}
        period={period}
        since={since}
      >
        <QueueField queues={data?.queues ?? []} number={number} onChange={setNumber} />
      </ReportHead>
      {now.isError && <ErrorAlert error={now.error} known={REPORT_ERRORS} />}
      <Calculating busy={now.isFetching} />
      {since && coverage(range, since) === "part" && (
        <SinceNote since={since} text={number ? "reports.queuesSince" : "reports.callsSince"} />
      )}
      <div className="grid gap-4 lg:grid-cols-5 print:block print:space-y-6">
        {now.isPending && <Spinner />}
        {data && <BusyHours data={data} period={period} className="lg:col-span-3" />}
        {data && <Lengths data={data} past={past.data} period={period} className="lg:col-span-2" />}
        <AnswerRate period={period} className="lg:col-span-3" />
        {data && <InTarget data={data} past={past.data} period={period} className="lg:col-span-2" />}
        {data && <Members data={data} period={period} className="lg:col-span-5" />}
        <Satisfaction period={period} />
      </div>
    </div>
  );
}

type CardProps = { data: Trends; past?: Trends; period: PeriodState; className: string };

/** From when on the calls, and what happens in queues, are stored. */
const callsSince = (d: Trends) => (d.queue ? d.queues_since : d.calls_since);

function BusyHours({ data, period: { range }, className }: CardProps) {
  const { t, i18n } = useTranslation();
  const average = dayCount(range) > 7;
  const count = (d: number, hour: number) => data.hours.find((h) => h.weekday === d && h.hour === hour)?.count ?? 0;
  const value = (d: number, hour: number) => {
    const days = data.weekdays[d] ?? 0;
    return days ? count(d, hour) / days : null;
  };
  return (
    <Panel
      title={t("reports.busyHours")}
      sub={t(average ? "reports.busyAverage" : data.queue ? "reports.busyEntered" : "reports.busyInbound")}
      testId="busy-hours"
      className={className}
    >
      {coverage(range, callsSince(data)) === "none" ? (
        <NoData />
      ) : !data.hours.length ? (
        <p className="text-muted">{t("reports.noCalls")}</p>
      ) : (
        <WeekMap
          hours={allHours(data.hours.map((h) => h.hour))}
          value={value}
          // A rare call must not look like none.
          show={(n) => n.toLocaleString(i18n.language, { maximumFractionDigits: n < 0.1 ? 2 : 1 })}
          link={(d, hour) =>
            callsLink(range, { ...(data.queue ? { queue: data.queue } : { direction: "inbound" }), weekday: d, hour })
          }
        />
      )}
    </Panel>
  );
}

function Lengths({ data, past, period: { range, before }, className }: CardProps) {
  const { t } = useTranslation();
  const { num } = useNumbers();
  const known = coverage(range, callsSince(data));
  const sum = (d: Trends) => d.lengths.reduce((all, l) => all + l.count, 0);
  const was = past && coverage(before, callsSince(data)) === "all" ? num(sum(past)) : undefined;
  const filter: Record<string, string> = data.queue
    ? { queue: data.queue, queue_result: "answered" }
    : { direction: "inbound", result: "answered" };
  const steps = (start: number, end: number | null) => {
    const [from, to] = [num(start / 60), num((end ?? 0) / 60)];
    if (!start) return t("reports.under", { to });
    return end === null ? t("reports.waitOver", { from }) : t("reports.waitRange", { from, to });
  };
  return (
    <Panel
      title={t("reports.lengths")}
      sub={known !== "none" && <WithBefore was={was}>{t("reports.answeredN", { n: num(sum(data)) })}</WithBefore>}
      testId="lengths"
      className={className}
    >
      <Columns
        title={t("reports.lengths")}
        first={t("reports.length")}
        empty={t("reports.noAnswered")}
        series={[{ label: t("reports.answeredCalls"), fill: "bg-chart1" }]}
        bars={data.lengths.map((l) => ({
          key: `l${l.start}`,
          tick: steps(l.start, l.end),
          label: t("reports.minutesRange", { range: steps(l.start, l.end) }),
          values: known === "none" ? null : [l.count],
          links: [callsLink(range, { ...filter, talk_from: l.start, ...(l.end === null ? {} : { talk_to: l.end }) })],
        }))}
      />
    </Panel>
  );
}

/** Weeks or months up to the end of the period; loads on its own, because a year takes longer. */
function AnswerRate({ period: { range, number }, className }: { period: PeriodState; className: string }) {
  const { t, i18n } = useTranslation();
  const { day, month } = useNumbers();
  const [scale, setScale] = useState<Scale>("weeks");
  const rates = useQuery({
    queryKey: ["reports", "rates", number, range.to, scale, i18n.language],
    queryFn: ({ signal }) => reportsApi.rates(number, range.to, scale, i18n.language, signal),
    ...KEEP,
    placeholderData: keepPreviousData,
  });
  const data = rates.data;
  const weeks = data?.scale !== "months";
  const title = t(weeks ? "reports.rateWeeks" : "reports.rateMonths");
  return (
    <Panel
      title={title}
      sub={t(number ? "reports.rateQueueNote" : "reports.rateNote")}
      side={
        <span className="print:hidden">
          <Segments
            label={t("reports.scale")}
            options={SCALES.map((s) => ({ value: s, label: t(`reports.scale.${s}`) }))}
            value={scale}
            onChange={setScale}
          />
        </span>
      }
      testId="answer-rate"
      className={className}
    >
      {rates.isError && <ErrorAlert error={rates.error} known={REPORT_ERRORS} />}
      <Calculating busy={rates.isFetching} />
      {rates.isPending && <Spinner />}
      {data && (
        <RateLine
          title={title}
          first={t(weeks ? "reports.weekOf" : "reports.month")}
          heads={[t("reports.answered"), t(number ? "reports.entered" : "reports.missed")]}
          empty={t("reports.noCalls")}
          labels={12}
          points={data.spans.map((s) => {
            const span = { from: s.first, to: s.last };
            const stored = coverage(span, data.since);
            return {
              key: s.first,
              tick: weeks ? day(s.first, { day: "numeric", month: "short" }) : month(s.first, true),
              label: weeks ? t("reports.period", { from: day(s.first), to: day(s.last) }) : month(s.first),
              counts: stored === "none" ? null : { part: s.answered, whole: s.total },
              second: number ? s.total : s.total - s.answered,
              links: number
                ? [callsLink(span, { queue: number, queue_result: "answered" }), callsLink(span, { queue: number })]
                : [callsLink(span, { direction: "inbound", result: "answered" }), callsLink(span, { lost: "any" })],
              open: !s.finished || stored === "part",
            };
          })}
        />
      )}
    </Panel>
  );
}

function InTarget({ data, past, period: { range, before }, className }: CardProps) {
  const { t, i18n } = useTranslation();
  const { num, percent, barLabel, barTick } = useNumbers();
  const title = t("reports.targetByDay", { s: num(data.target) });
  const known = coverage(range, data.queues_since);
  const first = data.queues_since && pbxToday(new Date(data.queues_since));
  const today = pbxToday();
  const queue = data.queue || "any";
  const bars = buckets(data.days, i18n.language);
  const points = bars.map((b) => {
    const days = b.days.filter((d) => first && d.date >= first && d.date <= today);
    const sum = (key: "answered" | "in_target") => days.reduce((all, d) => all + d[key], 0);
    return {
      key: b.from,
      tick: barTick(b, 0, bars.length),
      label: barLabel(b),
      counts: days.length ? { part: sum("in_target"), whole: sum("answered") } : null,
      second: sum("answered"),
      links: [
        callsLink(b, { queue, queue_result: "answered", wait_to: data.target }),
        callsLink(b, { queue, queue_result: "answered" }),
      ] as [string, string],
    };
  });
  const enough = points
    .flatMap((p) => (p.counts && p.counts.whole >= ENOUGH ? [{ ...p, rate: p.counts.part / p.counts.whole }] : []))
    .sort((a, b) => a.rate - b.rate);
  // Two days that are equally weak: neither is named.
  const weakest = enough.length > 1 && enough[0].rate < enough[1].rate ? enough[0] : undefined;
  const all = (d: Trends) => percent(d.days.reduce((n, x) => n + x.in_target, 0), d.answered);
  const was = past && coverage(before, data.queues_since) === "all" ? all(past) : undefined;
  return (
    <Panel
      title={title}
      sub={
        known !== "none" && (
          <>
            <WithBefore was={was}>{t("reports.targetOf", { rate: all(data), n: num(data.answered) })}</WithBefore>
            {weakest && (
              <span className="block" data-testid="weakest">
                {t("reports.weakest", { name: weakest.label, rate: percent(weakest.rate, 1) })}
              </span>
            )}
          </>
        )
      }
      testId="in-target"
      className={className}
    >
      <RateLine
        title={title}
        first={t(bars[0]?.month ? "reports.month" : "reports.day")}
        heads={[t("reports.inTime"), t("reports.answered")]}
        empty={t("reports.noQueueCalls")}
        points={points}
      />
    </Panel>
  );
}

const COLUMNS = ["name", "answered", "not_picked_up", "talk_average", "ring_average"] as const;
type Column = (typeof COLUMNS)[number];
const HEADS: Record<Column, string> = {
  name: "reports.member",
  answered: "reports.answeredShare",
  not_picked_up: "reports.notPickedUp",
  talk_average: "reports.talkAverage",
  ring_average: "reports.ringAverage",
};

function Members({ data, period: { range }, className }: CardProps) {
  const { t, i18n } = useTranslation();
  const { percent, time } = useNumbers();
  const [sort, setSort] = useState<{ by: Column; down: boolean }>({ by: "name", down: false });
  const queue = data.queue || "any";
  const label = (m: TrendMember) =>
    m.name && m.name !== m.number ? t("reports.named", { name: m.name, number: m.number }) : m.number;
  const compare = (a: TrendMember, b: TrendMember) => {
    if (sort.by === "name") return label(a).localeCompare(label(b), i18n.language);
    return (a[sort.by] ?? -1) - (b[sort.by] ?? -1);
  };
  const rows = [...data.members].sort((a, b) => (sort.down ? compare(b, a) : compare(a, b)));
  // Names from A, numbers from the highest.
  const choose = (by: Column) => setSort((s) => ({ by, down: s.by === by ? !s.down : by !== "name" }));
  return (
    <Panel title={t("reports.compareMembers")} sub={t("reports.compareNote")} testId="members" className={className}>
      {coverage(range, data.queues_since) === "none" ? (
        <NoData />
      ) : !rows.length ? (
        <p className="text-muted">{t("reports.noQueueCalls")}</p>
      ) : (
        <Table
          caption={t("reports.compareMembers")}
          sorted={{ column: COLUMNS.indexOf(sort.by), down: sort.down }}
          head={COLUMNS.map((c) => (
            <button key={c} type="button" onClick={() => choose(c)} className="text-start underline-offset-4 hover:underline">
              {t(HEADS[c])}
              <span aria-hidden="true" className="inline-block w-4 text-center">
                {sort.by === c && (sort.down ? "↓" : "↑")}
              </span>
            </button>
          ))}
        >
          {rows.map((m) => (
            <tr key={m.number} className="border-t border-line" data-testid={`member-${m.number}`}>
              <th scope="row" className="p-2 text-start font-medium">
                {label(m)}
              </th>
              <td className="p-2">
                <Calls to={callsLink(range, { queue, member: m.number })} n={m.answered} />{" "}
                <span className="text-muted">({percent(m.answered, data.answered)})</span>
                <span aria-hidden="true" className="mt-1 block h-2 max-w-48 print:hidden min-w-16 overflow-hidden rounded-full bg-key">
                  <span
                    className="block h-full rounded-full bg-chart1"
                    style={{ width: `${data.answered ? (m.answered / data.answered) * 100 : 0}%` }}
                  />
                </span>
              </td>
              <td className="p-2">
                <Calls
                  to={callsLink(range, { queue, member: m.number, member_result: "not-picked-up" })}
                  n={m.not_picked_up}
                />
              </td>
              <td className="p-2">{m.talk_average === null ? NONE : time(m.talk_average)}</td>
              <td className="p-2">{m.ring_average === null ? NONE : time(m.ring_average)}</td>
            </tr>
          ))}
        </Table>
      )}
    </Panel>
  );
}

function NoData() {
  const { t } = useTranslation();
  return <p className="text-muted">{t("reports.noData")}</p>;
}

function WithBefore({ was, children }: { was: string | undefined; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <>
      {children}
      {was !== undefined && ` · ${t("reports.was", { value: isolate(was) })}`}
    </>
  );
}

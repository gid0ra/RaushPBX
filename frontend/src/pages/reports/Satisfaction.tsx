import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";
import { useState } from "react";
import { Trans, useTranslation } from "react-i18next";

import { type LowScore, REPORT_ERRORS, reportsApi, type Scale, SCALES, type SurveyReport } from "../../api/reports";
import { useAuth } from "../../auth";
import { Calculating } from "../../components/Calculating";
import { btn } from "../../components/Dialog";
import { ErrorAlert } from "../../components/Form";
import { Segments } from "../../components/Segments";
import { Spinner } from "../../components/Spinner";
import { formatTime } from "../../format";
import { Panel } from "../dashboard/parts";
import { useNumbers } from "./numbers";
import { Calls, NONE, Shares, Table } from "./parts";
import { callsLink, coverage, type PeriodState } from "./period";
import { RateLine } from "./RateLine";
import { KEEP } from "./SummaryPage";

/** With fewer scores, an average says little about a person. */
const ENOUGH = 10;
/** Answered calls that are not in the base. */
const APART = ["transferred", "off"] as const;

const useScore = () => {
  const { i18n } = useTranslation();
  return (n: number) =>
    n.toLocaleString(i18n.language, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
};

const named = (t: TFunction, number: string, name: string) =>
  name && name !== number ? t("reports.named", { name, number }) : number;

/** Scores of the survey after a call in a queue, for the period and queue of the page. */
export function Satisfaction({ period }: { period: PeriodState }) {
  const { t, i18n } = useTranslation();
  const { range, number } = period;
  const [scale, setScale] = useState<Scale>("weeks");
  const survey = useQuery({
    queryKey: ["reports", "survey", number, range, scale, i18n.language],
    queryFn: ({ signal }) => reportsApi.survey(number, range, scale, i18n.language, signal),
    ...KEEP,
    placeholderData: keepPreviousData,
  });
  const data = survey.data;
  if (!data || !data.asked)
    return (
      <Panel title={t("reports.survey")} testId="survey" className="lg:col-span-5">
        {survey.isError && <ErrorAlert error={survey.error} known={REPORT_ERRORS} />}
        <Calculating busy={survey.isFetching} />
        {survey.isPending && <Spinner />}
        {data && <p className="text-muted">{t("reports.survey.none")}</p>}
      </Panel>
    );
  return (
    <>
      <Scores data={data} period={period} busy={survey.isFetching} error={survey.error} />
      <Trend data={data} period={period} scale={scale} onScale={setScale} />
      <Agents data={data} period={period} />
      <LowScores data={data} period={period} />
    </>
  );
}

type CardProps = { data: SurveyReport; period: PeriodState };

function Scores({ data, period: { range }, busy, error }: CardProps & { busy: boolean; error: Error | null }) {
  const { t } = useTranslation();
  const { num, percent } = useNumbers();
  const score = useScore();
  const queue = data.queue || "any";
  const link = (survey: string) => callsLink(range, { queue, survey });
  return (
    <Panel title={t("reports.survey")} sub={t("reports.survey.note")} testId="survey" className="lg:col-span-2">
      {error && <ErrorAlert error={error} known={REPORT_ERRORS} />}
      <Calculating busy={busy} />
      {data.average !== null && (
        <p className="text-3xl font-bold" data-testid="survey-average">
          {t("reports.survey.average", { score: score(data.average) })}
        </p>
      )}
      <p data-testid="survey-base">
        <Trans
          i18nKey="reports.survey.base"
          values={{ scored: num(data.scored), asked: num(data.asked), share: percent(data.scored, data.asked) }}
          components={{
            scored: <Calls to={link("scored")} n={data.scored}>{num(data.scored)}</Calls>,
            asked: <Calls to={link("asked")} n={data.asked}>{num(data.asked)}</Calls>,
          }}
        />
      </p>
      <Shares
        title={t("reports.survey.scores")}
        fill="bg-chart1"
        empty={t("reports.survey.noScores")}
        rows={data.scores.map((s) => ({
          key: `score${s.score}`,
          label: t("reports.survey.score", { score: num(s.score) }),
          n: s.count,
          to: link(String(s.score)),
        }))}
      />
      {(data.transferred > 0 || data.off > 0) && (
        <dl className="text-[0.8125rem] text-muted" data-testid="survey-apart">
          {APART.filter((k) => data[k] > 0).map((k) => (
            <div key={k} className="flex flex-wrap gap-x-2">
              <dt>{t(`reports.survey.${k}`)}</dt>
              <dd>
                <Calls to={link(k)} n={data[k]} />
              </dd>
            </div>
          ))}
        </dl>
      )}
    </Panel>
  );
}

function Trend({ data, scale, onScale }: CardProps & { scale: Scale; onScale: (s: Scale) => void }) {
  const { t } = useTranslation();
  const { day, month } = useNumbers();
  const score = useScore();
  // The one of the numbers: while another scale loads, the old ones stay.
  const weeks = data.scale === "weeks";
  const title = t(weeks ? "reports.survey.weeks" : "reports.survey.months");
  const queue = data.queue || "any";
  return (
    <Panel
      title={title}
      sub={t("reports.survey.trendNote")}
      side={
        <span className="print:hidden">
          <Segments
            label={t("reports.survey.scale")}
            options={SCALES.map((s) => ({ value: s, label: t(`reports.scale.${s}`) }))}
            value={scale}
            onChange={onScale}
          />
        </span>
      }
      testId="survey-trend"
      className="lg:col-span-3"
    >
      <RateLine
        title={title}
        first={t(weeks ? "reports.weekOf" : "reports.month")}
        heads={[t("reports.survey.count"), t("reports.survey.asked")]}
        last={t("reports.survey.averageHead")}
        show={(sum, count) => score(sum / count)}
        scale={[1, 5]}
        empty={t("reports.survey.noScores")}
        labels={12}
        points={data.spans.map((s) => {
          const span = { from: s.first, to: s.last };
          const stored = coverage(span, data.since);
          return {
            key: s.first,
            tick: weeks ? day(s.first, { day: "numeric", month: "short" }) : month(s.first, true),
            label: weeks ? t("reports.period", { from: day(s.first), to: day(s.last) }) : month(s.first),
            counts: stored === "none" ? null : { part: (s.average ?? 0) * s.scored, whole: s.scored },
            firstNumber: s.scored,
            second: s.asked,
            links: [callsLink(span, { queue, survey: "scored" }), callsLink(span, { queue, survey: "asked" })],
            open: !s.finished || stored === "part",
          };
        })}
      />
    </Panel>
  );
}

function Agents({ data, period: { range } }: CardProps) {
  const { t } = useTranslation();
  const { percent } = useNumbers();
  const score = useScore();
  const queue = data.queue || "any";
  const title = t("reports.survey.members");
  return (
    <Panel title={title} sub={t("reports.survey.membersNote")} testId="survey-members" className="lg:col-span-5">
      <Table
        caption={title}
        head={["reports.member", "reports.survey.averageHead", "reports.survey.count", "reports.survey.asked", "reports.survey.share"].map((k) => t(k))}
      >
        {data.members.map((m) => {
          const link = (survey: string) => callsLink(range, { queue, member: m.number, survey });
          const few = m.scored < ENOUGH;
          return (
            <tr key={m.number} className="border-t border-line" data-testid={`survey-member-${m.number}`}>
              <th scope="row" className="p-2 text-start font-medium">
                {named(t, m.number, m.name)}
              </th>
              <td className={`p-2 ${few ? "text-muted" : "font-semibold"}`}>
                {m.average === null ? NONE : score(m.average)}
                {few && m.average !== null && ` · ${t("reports.survey.few")}`}
              </td>
              <td className="p-2">
                <Calls to={link("scored")} n={m.scored} />
              </td>
              <td className="p-2">
                <Calls to={link("asked")} n={m.asked} />
              </td>
              <td className="p-2">{percent(m.scored, m.asked)}</td>
            </tr>
          );
        })}
      </Table>
    </Panel>
  );
}

function LowScores({ data, period: { range } }: CardProps) {
  const { t, i18n } = useTranslation();
  const { num } = useNumbers();
  const { can } = useAuth();
  const mayMark = can("reports.manage");
  const queryClient = useQueryClient();
  const mark = useMutation({
    mutationFn: ({ id, done }: { id: number; done: boolean }) => reportsApi.followUp(id, done),
    // Also shows what somebody else marked in the meantime.
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["reports", "survey"] }),
  });
  const title = t("reports.survey.low");
  const when = (at: string) => formatTime(at, i18n.language, { dateStyle: "short", timeStyle: "short" });
  const queue = data.queue || "any";
  const head = ["score", "caller", "agent", "time", "followUp"].map((k) => t(`reports.survey.low.${k}`));
  const row = (low: LowScore) => (
    <tr key={low.event_id} className="border-t border-line" data-testid={`low-${low.event_id}`}>
      <td className="p-2 font-semibold">{num(low.score)}</td>
      <td className="p-2">
        <bdi dir="ltr">{low.caller || NONE}</bdi>
      </td>
      <td className="p-2">{low.member ? named(t, low.member, low.member_name) : NONE}</td>
      <td className="p-2 whitespace-nowrap">
        <Calls to={callsLink(range, { queue, score_id: low.event_id })} n={1}>
          {when(low.start)}
        </Calls>
      </td>
      <td className="p-2">
        <span className="flex flex-wrap items-center gap-2">
          {low.done_at
            ? t("reports.survey.low.done", { name: low.done_by, time: when(low.done_at) })
            : !mayMark && t("reports.survey.low.open")}
          {mayMark && (
            <button
              type="button"
              className={`${btn.small} print:hidden`}
              disabled={mark.isPending}
              aria-label={t(low.done_at ? "reports.survey.low.undoOf" : "reports.survey.low.markOf", {
                caller: low.caller || NONE,
                time: when(low.start),
              })}
              onClick={() => mark.mutate({ id: low.event_id, done: !low.done_at })}
            >
              {t(low.done_at ? "reports.survey.low.undo" : "reports.survey.low.mark")}
            </button>
          )}
        </span>
      </td>
    </tr>
  );
  return (
    <Panel
      title={title}
      sub={t("reports.survey.low.note")}
      side={
        data.low_total > 0 && (
          <p data-testid="low-count">
            <Calls to={callsLink(range, { queue, survey: "low" })} n={data.low_total}>
              {t("reports.survey.low.count", { n: num(data.low_total), done: num(data.low_done) })}
            </Calls>
          </p>
        )
      }
      testId="survey-low"
      className="lg:col-span-5"
    >
      {mark.isError && <ErrorAlert error={mark.error} known={REPORT_ERRORS} />}
      {!data.low.length ? (
        <p className="text-muted">{t("reports.survey.low.none")}</p>
      ) : (
        <Table caption={title} head={head}>
          {data.low.map(row)}
        </Table>
      )}
      {data.low_total > data.low.length && (
        <p className="text-[0.8125rem] text-muted">{t("reports.survey.low.more", { n: num(data.low.length) })}</p>
      )}
    </Panel>
  );
}

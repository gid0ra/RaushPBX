import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { formatWait, type MemberState, type QueueStatus } from "../../api/queues";
import type { Report } from "../../api/reports";
import { Dot } from "../../components/Form";
import { useNumbers } from "../reports/numbers";
import { Panel } from "./parts";

const MEMBER_DOT: Record<MemberState, string> = {
  available: "bg-good",
  ringing: "bg-info",
  in_call: "bg-warn",
  paused: "bg-off",
  unavailable: "bg-bad",
  unknown: "bg-off",
};

/** Who waits in each queue, and how many of its members are free. */
export function QueuesNow({
  queues,
  report,
  className,
}: {
  queues: QueueStatus[];
  /** Of today, for the share answered in time; undefined without the right to see reports. */
  report: Report | undefined;
  className?: string;
}) {
  const { t } = useTranslation();
  const { num, percent } = useNumbers();
  const answered = report?.queue_totals.answered ?? 0;
  return (
    <Panel title={t("dashboard.queues")} sub={t("dashboard.queues.sub")} testId="queues" className={className}>
      {report && answered > 0 && (
        <p data-testid="in-target" className="flex flex-wrap items-baseline justify-between gap-x-3 rounded-md bg-canvas px-3 py-2">
          <Link to={`/reports/queues?from=${report.first}&to=${report.last}`} className="text-link underline-offset-4 hover:underline">
            {t("dashboard.inTarget", { s: num(report.target) })}
          </Link>
          <b className="font-semibold">
            {percent(report.queue_totals.in_target, answered)}
          </b>
        </p>
      )}
      <ul className="space-y-4">
        {queues.map((q) => {
          const free = q.members.filter((m) => m.state === "available").length;
          return (
            <li key={q.number} data-testid={`queue-status-${q.number}`} className="space-y-1.5">
              <div className="flex flex-wrap justify-between gap-x-3">
                <h3 className="font-semibold">{t("dashboard.queueTitle", { name: q.name, number: q.number })}</h3>
                <p className={q.waiting === 0 ? "text-muted" : free ? "" : "text-bad"}>
                  {q.waiting === 0
                    ? t("dashboard.queueNobody")
                    : t("dashboard.queueWaiting", { count: q.waiting, n: num(q.waiting) })}
                  {q.longest_wait_seconds != null &&
                    ` · ${t("dashboard.queueLongest", { time: formatWait(q.longest_wait_seconds) })}`}
                </p>
              </div>
              {/* One box for each member, the free ones first. */}
              <div aria-hidden="true" className="flex gap-1">
                {q.members.map((m, i) => (
                  <span key={m.number} className={`h-2.5 flex-1 rounded-full ${i < free ? "bg-accent" : "bg-soft"}`} />
                ))}
              </div>
              <details className="text-[0.8125rem] text-muted">
                <summary className="w-fit cursor-pointer">
                  {t("dashboard.queueFree", { count: free, n: num(free), total: num(q.members.length) })}
                </summary>
                <ul className="mt-1.5 space-y-1 text-ink">
                  {q.members.map((m) => (
                    <li key={m.number} data-testid={`queue-member-${q.number}-${m.number}`} className="flex items-center gap-2">
                      <Dot className={MEMBER_DOT[m.state]} />
                      <span dir="ltr">{m.number}</span>
                      {m.display_name && <span className="truncate">{m.display_name}</span>}
                      <span className="ms-auto text-xs text-muted">{t(`queues.member.${m.state}`)}</span>
                    </li>
                  ))}
                </ul>
                <p className="mt-1.5">
                  {t("dashboard.queueCounts", { completed: num(q.completed), abandoned: num(q.abandoned) })}
                </p>
              </details>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import type { QueueNumbers, Range, Report } from "../../api/reports";
import { useNumbers } from "./numbers";
import { Calls, NONE, Table } from "./parts";
import { callsLink, coverage } from "./period";
import { SinceNote } from "./SummaryPage";

/** All queues side by side; the last row counts each call once. */
export function QueueTable({ report, range }: { report: Report; range: Range }) {
  const { t } = useTranslation();
  const { num, percent, time } = useNumbers();
  const known = coverage(range, report.queues_since);
  if (known === "none") return <p className="text-muted">{t("reports.noData")}</p>;

  const cells = (q: QueueNumbers, queue = "any") => {
    const link = (filter: Record<string, string | number> = {}) => callsLink(range, { queue, ...filter });
    const gone = q.abandoned;
    return (
      <>
        <td className="p-2">
          <Calls to={link()} n={q.entered} />
        </td>
        <td className="p-2">
          <Calls to={link({ queue_result: "answered" })} n={q.answered} />{" "}
          <span className="text-muted">({percent(q.answered, q.entered)})</span>
        </td>
        <td className="p-2">
          <Calls to={link({ queue_result: "abandoned" })} n={gone} />{" "}
          <span className="text-muted">({percent(gone, q.entered)})</span>
        </td>
        <td className="p-2">
          <Calls to={link({ queue_result: "left" })} n={q.left} />
        </td>
        <td className="p-2">
          <Calls to={link({ queue_result: "refused" })} n={q.refused} />
        </td>
        <td className="p-2">{q.wait_average === null ? NONE : time(q.wait_average)}</td>
        <td className="p-2">
          <Calls to={link({ queue_result: "answered", wait_to: report.target })} n={q.in_target}>
            {percent(q.in_target, q.answered)}
          </Calls>
        </td>
      </>
    );
  };

  return (
    <>
      {known === "part" && report.queues_since && (
        <SinceNote since={report.queues_since} text="reports.queuesSince" />
      )}
      {report.queues.length === 0 ? (
        <p className="text-muted">{t("reports.noQueueCalls")}</p>
      ) : (
        <Table
          caption={t("reports.queues")}
          head={[
            t("reports.queue"),
            t("reports.entered"),
            t("reports.answered"),
            t("reports.abandoned"),
            t("reports.left"),
            t("reports.refused"),
            t("reports.waitAverage"),
            t("reports.inTarget", { s: num(report.target) }),
          ]}
        >
          {report.queues.map((q) => (
            <tr key={q.number} className="border-t border-line" data-testid={`queue-${q.number}`}>
              <th scope="row" className="p-2 text-start font-medium">
                <Link
                  className="text-link underline-offset-4 hover:underline"
                  to={{
                    pathname: "/reports/queues",
                    search: new URLSearchParams({ ...range, n: q.number }).toString(),
                  }}
                >
                  {q.name ? t("reports.named", { name: q.name, number: q.number }) : q.number}
                </Link>
              </th>
              {cells(q, q.number)}
            </tr>
          ))}
          {report.queues.length > 1 && (
            <tr className="border-t border-line bg-canvas" data-testid="queue-any">
              <th scope="row" className="p-2 text-start font-medium">
                {t("reports.allQueues")}
              </th>
              {cells(report.queue_totals)}
            </tr>
          )}
        </Table>
      )}
      <p className="text-[0.8125rem] text-muted">{t("reports.queuesNote")}</p>
    </>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { callRecordsApi, emptyFilters, formatSeconds } from "../../api/callRecords";
import { CallResult } from "../../components/CallResult";
import { formatTime } from "../../format";
import { Panel } from "./parts";

const SHOWN = 6;
const NONE = "–";
const TIME = { timeStyle: "short" } as const;
/** On a phone the direction, the time and the duration are written under the caller. */
const COLUMNS = [
  { key: "from" },
  { key: "to" },
  { key: "direction", wide: true },
  { key: "time", wide: true },
  { key: "talk", wide: true },
  { key: "result" },
];
const WIDE = "hidden sm:table-cell";

/** The last calls of today; the whole list is a page of its own. */
export function RecentCalls({ day, names, refresh }: { day: string; names: Map<string, string>; refresh: number }) {
  const { t, i18n } = useTranslation();
  const calls = useQuery({
    queryKey: ["cdr", "recent", day],
    queryFn: ({ signal }) => callRecordsApi.list(emptyFilters(day), 1, SHOWN, signal),
    refetchInterval: refresh,
  });
  const party = (number: string) => (
    <>
      <bdi dir="ltr">{number || NONE}</bdi> {names.get(number)}
    </>
  );
  return (
    <Panel
      title={t("dashboard.recent")}
      testId="recent-calls"
      side={
        <Link to={`/calls?from=${day}&to=${day}`} className="text-link underline-offset-4 hover:underline">
          {t("dashboard.recentAll")}
        </Link>
      }
    >
      {!calls.data ? (
        <p className="text-muted">{t(calls.isError ? "common.unknown" : "common.loading")}</p>
      ) : calls.data.items.length === 0 ? (
        <p className="text-muted">{t("dashboard.hours.none")}</p>
      ) : (
        <table className="w-full">
          <caption className="sr-only">{t("dashboard.recent")}</caption>
          <thead className="text-[0.8125rem] text-muted">
            <tr>
              {COLUMNS.map(({ key, wide }) => (
                <th
                  key={key}
                  scope="col"
                  className={`border-b border-line py-2 pe-4 text-start font-normal ${wide ? WIDE : ""}`}
                >
                  {t(`calls.col.${key}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {calls.data.items.map((c) => {
              const direction = t(`calls.direction.${c.direction}`);
              const time = c.start ? formatTime(c.start, i18n.language, TIME) : NONE;
              const talk = <bdi dir="ltr">{c.result === "answered" ? formatSeconds(c.talk) : NONE}</bdi>;
              return (
                <tr key={c.id} data-testid="recent-call">
                  <td className="py-2.5 pe-4">
                    {party(c.from_number)}
                    <span className="block text-[0.8125rem] text-muted sm:hidden">
                      {direction} · {time} · {talk}
                    </span>
                  </td>
                  {/* The extension an incoming call reached; of an outgoing one it is the caller. */}
                  <td className="py-2.5 pe-4">{party((c.direction === "inbound" && c.extension) || c.to_number)}</td>
                  <td className={`py-2.5 pe-4 ${WIDE}`}>{direction}</td>
                  <td className={`py-2.5 pe-4 ${WIDE}`}>{time}</td>
                  <td className={`py-2.5 pe-4 ${WIDE}`}>{talk}</td>
                  <td className="py-2.5">
                    <CallResult result={c.result} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Panel>
  );
}

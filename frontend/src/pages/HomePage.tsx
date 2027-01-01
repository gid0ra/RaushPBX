import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { ApiError, apiGet, type Health } from "../api/client";
import { type ExtensionState, extensionsApi } from "../api/extensions";
import { formatWait, queuesApi } from "../api/queues";
import { reportsApi } from "../api/reports";
import { statusApi } from "../api/status";
import { trunksApi } from "../api/trunks";
import { useAuth } from "../auth";
import { Dot, EmptyNote } from "../components/Form";
import { longDate, pbxToday } from "../format";
import { addDays } from "../shamsi";
import { Attention } from "./dashboard/Attention";
import { CallMix } from "./dashboard/CallMix";
import { HoursChart } from "./dashboard/HoursChart";
import { LiveCalls } from "./dashboard/LiveCalls";
import { Panel, Stat } from "./dashboard/parts";
import { QueuesNow } from "./dashboard/QueuesNow";
import { RecentCalls } from "./dashboard/RecentCalls";
import { type HealthView, ServerPanel } from "./dashboard/ServerPanel";
import { callsLink } from "./reports/period";
import { TrunkStateLabel } from "./trunks/TrunksPage";
import { PageHead } from "../components/PageHead";

/** The dashboard refreshes this often; the API caches Asterisk answers for 5 s as well. */
export const REFRESH_MS = 5_000;

function useHealth(): HealthView {
  const { data, error, isPending } = useQuery({
    queryKey: ["health"],
    queryFn: () => apiGet<Health>("/health"),
    refetchInterval: 15_000,
    retry: false,
  });
  if (isPending) return "checking";
  if (data) return data.status === "ok" ? "ok" : "degraded";
  return error instanceof ApiError && error.status === 503 ? "degraded" : "unreachable";
}

const STATE_DOT: Partial<Record<ExtensionState, string>> = {
  online: "bg-good",
  unreachable: "bg-warn",
};

const NONE = "–";

const ICON = {
  phone: "M5 3h4l2 5-3 2a12 12 0 0 0 6 6l2-3 5 2v4a2 2 0 0 1-2 2A17 17 0 0 1 3 5a2 2 0 0 1 2-2z",
  check: "M4 12l5 5L20 6",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  cross: "M6 6l12 12M18 6L6 18",
};

/** The reports of today and yesterday: the hours move slowly, and a report is work for the server. */
const REPORT_MS = 60_000;

function address(ip: string | null, port: number | null): string {
  if (!ip) return NONE;
  return port ? `${ip}:${port}` : ip;
}

/** At most this many numbers of phones that are offline; the rest is counted. */
const OFFLINE_SHOWN = 4;

export function HomePage() {
  const { t, i18n } = useTranslation();
  const health = useHealth();
  const { can } = useAuth();
  const live = { refetchInterval: REFRESH_MS };
  const status = useQuery({ queryKey: ["status"], queryFn: statusApi.asterisk, ...live });
  const extStatus = useQuery({ queryKey: ["extensions", "status"], queryFn: extensionsApi.status, ...live });
  const trunkStatus = useQuery({ queryKey: ["trunks", "status"], queryFn: trunksApi.status, ...live });
  const queueStatus = useQuery({ queryKey: ["queues", "status"], queryFn: queuesApi.status, ...live });
  const liveCalls = useQuery({ queryKey: ["status", "calls"], queryFn: statusApi.calls, ...live });
  const todayCalls = useQuery({ queryKey: ["status", "today"], queryFn: statusApi.today, ...live });
  const server = useQuery({ queryKey: ["status", "server"], queryFn: statusApi.server, ...live });

  const num = (n: number) => n.toLocaleString(i18n.language);
  const NOT_KNOWN = <span title={t("common.unknown")}>{NONE}</span>;

  const calls = liveCalls.data?.asterisk_state === "up" ? liveCalls.data.items : null;
  const talking = calls?.filter((c) => c.state === "talking") ?? [];
  const talkingInside = talking.filter((c) => c.direction === "internal").length;

  const queues = queueStatus.data?.items ?? [];
  const queuesKnown = queueStatus.data?.asterisk_state === "up";
  const waiting = queues.reduce((sum, q) => sum + q.waiting, 0);
  const longest = Math.max(0, ...queues.map((q) => q.longest_wait_seconds ?? 0));

  const c = todayCalls.data;
  const day = c?.day ?? "";
  const canReport = can("reports.view");
  const report = useQuery({
    queryKey: ["reports", "calls", day, day],
    queryFn: ({ signal }) => reportsApi.calls({ from: day, to: day }, signal),
    enabled: canReport && !!day,
    refetchInterval: REPORT_MS,
  });
  const dayBefore = day && addDays(day, -1);
  const yesterday = useQuery({
    queryKey: ["reports", "calls", dayBefore, dayBefore],
    queryFn: ({ signal }) => reportsApi.calls({ from: dayBefore, to: dayBefore }, signal),
    enabled: canReport && !!day,
    staleTime: Infinity,
  });
  // The same full hours of both days (the running hour would always look like less), and only when
  // all of yesterday was stored.
  const sum = (hours: { hour: number; total: number }[]) =>
    hours.filter((h) => c && h.hour < c.hour).reduce((a, h) => a + h.total, 0);
  const soFar = sum(c?.hours ?? []);
  const before =
    c && c.hour > 0 && yesterday.data?.calls_since && pbxToday(new Date(yesterday.data.calls_since)) < dayBefore
      ? sum(yesterday.data.hours)
      : null;
  const listed = (filter: Record<string, string> = {}) =>
    canReport && c ? callsLink({ from: day, to: day }, filter) : undefined;
  const counts = status.data?.extensions;
  const phones = extStatus.data?.items ?? [];
  const registered = phones.filter((e) => e.contacts.length > 0);
  const offline = phones.filter((e) => e.state === "offline" || e.state === "unreachable").map((e) => e.number);
  const offlineList = offline.slice(0, OFFLINE_SHOWN);

  return (
    <section className="space-y-4">
      <PageHead title={t("dashboard.title")} sub={c && longDate(c.day, i18n.language)} />

      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <Stat
          testId="card-calls"
          tone="good"
          icon={ICON.phone}
          title={t("dashboard.callsToday")}
          value={c ? num(c.total) : NOT_KNOWN}
          to={listed()}
        >
          {c && before !== null && (
            <p>
              {t("dashboard.before", {
                hour: num(c.hour),
                now: num(soFar),
                then: num(before),
              })}
            </p>
          )}
        </Stat>
        <Stat
          testId="card-answered"
          tone="info"
          icon={ICON.check}
          title={t("dashboard.answered")}
          value={c ? num(c.answered) : NOT_KNOWN}
          to={listed({ result: "answered" })}
        >
          {c && c.total > 0 && (
            <p>
              {t("dashboard.answeredShare", {
                percent: (c.answered / c.total).toLocaleString(i18n.language, {
                  style: "percent",
                  maximumFractionDigits: 0,
                }),
              })}
            </p>
          )}
        </Stat>
        <Stat
          testId="card-talking"
          tone="warn"
          icon={ICON.clock}
          title={t("dashboard.talking")}
          value={calls ? num(talking.length) : NOT_KNOWN}
        >
          {talking.length > 0 && (
            <p>
              {t("dashboard.talkingWhere", {
                outside: num(talking.length - talkingInside),
                inside: num(talkingInside),
              })}
            </p>
          )}
          <p data-testid="card-waiting">
            {t("dashboard.waitingNow", { n: queuesKnown ? num(waiting) : NONE })}
            {waiting > 0 && ` · ${t("dashboard.queueLongest", { time: formatWait(longest) })}`}
          </p>
        </Stat>
        <Stat
          testId="card-missed"
          tone="bad"
          icon={ICON.cross}
          title={t("dashboard.missed")}
          value={c ? num(c.inbound_missed) : NOT_KNOWN}
          to={listed({ lost: "any" })}
        >
          <p>{t("dashboard.missedNote")}</p>
        </Stat>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        {c ? <CallMix today={c} className="lg:col-span-2" /> : <NotYet title={t("dashboard.mix")} query={todayCalls} className="lg:col-span-2" />}
        <Attention
          className="lg:col-span-3"
          asterisk={status.data?.asterisk}
          health={health}
          extensions={phones}
          trunks={trunkStatus.data?.items ?? []}
          queues={queues}
          server={server.data}
          complete={
            health === "ok" &&
            status.data?.asterisk.state === "up" &&
            trunkStatus.data?.asterisk_state === "up" &&
            extStatus.data?.asterisk_state === "up" &&
            queuesKnown &&
            server.data?.disk != null
          }
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        {c ? (
          <HoursChart today={c} report={report.data} className={queues.length ? "lg:col-span-3" : "lg:col-span-5"} />
        ) : (
          <NotYet title={t("dashboard.hours")} query={todayCalls} className={queues.length ? "lg:col-span-3" : "lg:col-span-5"} />
        )}
        {queues.length > 0 && <QueuesNow queues={queues} report={report.data} className="lg:col-span-2" />}
      </div>

      <LiveCalls calls={calls} loading={liveCalls.isPending} />
      {canReport && c && (
        <RecentCalls day={c.day} names={new Map(phones.map((e) => [e.number, e.display_name]))} refresh={REFRESH_MS} />
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title={t("dashboard.trunks")} testId="trunks">
          {trunkStatus.isPending ? (
            <p>{t("common.loading")}</p>
          ) : !trunkStatus.data?.items.length ? (
            <EmptyNote>{t("dashboard.noTrunks")}</EmptyNote>
          ) : (
            <ul className="divide-y divide-line">
              {trunkStatus.data.items.map((tr) => (
                <li
                  key={tr.name}
                  data-testid={`trunk-status-${tr.name}`}
                  className="flex flex-wrap items-center justify-between gap-x-4 py-2.5 first:pt-0"
                >
                  <span className="font-medium">{tr.label}</span>
                  <span className="flex items-center gap-3">
                    {tr.rtt_ms != null && (
                      <span className="text-[0.8125rem] text-muted">
                        {t("dashboard.ms", {
                          ms: tr.rtt_ms.toLocaleString(i18n.language, { maximumFractionDigits: 1 }),
                        })}
                      </span>
                    )}
                    <TrunkStateLabel state={tr.state} />
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <ServerPanel server={server.data} asterisk={status.data?.asterisk} health={health} />
      </div>

      <Panel
        title={t("dashboard.registered")}
        sub={
          <span data-testid="card-extensions">
            {t("dashboard.online", {
              n: counts?.online != null ? num(counts.online) : NONE,
              total: counts ? num(counts.enabled) : NONE,
            })}
            {offline.length > 0 &&
              ` · ${t("dashboard.offline", {
                count: offline.length,
                list: offlineList.join(t("dashboard.listSeparator")),
                context: offline.length > OFFLINE_SHOWN ? "more" : undefined,
                more: num(offline.length - OFFLINE_SHOWN),
              })}`}
            {counts && ` · ${t("dashboard.totalExtensions", { count: counts.total })}`}
          </span>
        }
      >
        {extStatus.isPending ? (
          <p>{t("common.loading")}</p>
        ) : registered.length === 0 ? (
          <EmptyNote>
            {t("dashboard.noneRegistered")}
          </EmptyNote>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full" data-testid="registered">
              <thead className="text-muted">
                <tr>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">{t("extensions.number")}</th>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">{t("extensions.name")}</th>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">{t("extensions.status")}</th>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">{t("dashboard.ip")}</th>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">{t("dashboard.userAgent")}</th>
                  <th scope="col" className="py-2 pe-4 text-start font-medium">{t("dashboard.latency")}</th>
                </tr>
              </thead>
              <tbody>
                {registered.flatMap((e) =>
                  e.contacts.map((c, i) => (
                    <tr
                      key={`${e.number}-${i}`}
                      data-testid={`reg-${e.number}`}
                      className="border-t border-line"
                    >
                      <td className="py-2.5 pe-4">
                        <bdi dir="ltr">{e.number}</bdi>
                      </td>
                      <td className="py-2.5 pe-4">{e.display_name}</td>
                      <td className="py-2.5 pe-4">
                        <span className="inline-flex items-center gap-2">
                          <Dot className={STATE_DOT[e.state] ?? "bg-off"} />
                          {t(`extensions.state.${e.state}`)}
                        </span>
                      </td>
                      <td className="py-2.5 pe-4">
                        <bdi dir="ltr">
                          {address(c.ip, c.port)}
                        </bdi>
                      </td>
                      <td className="py-2.5 pe-4">
                        <bdi dir="ltr">{c.user_agent ?? NONE}</bdi>
                      </td>
                      <td className="py-2.5 pe-4">
                        {c.rtt_ms == null
                          ? NONE
                          : t("dashboard.ms", {
                              ms: c.rtt_ms.toLocaleString(i18n.language, { maximumFractionDigits: 1 }),
                            })}
                      </td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <p className="text-[0.8125rem] text-muted">{t("dashboard.refreshNote")}</p>
    </section>
  );
}

function NotYet({ title, query, className }: { title: string; query: { isError: boolean }; className: string }) {
  const { t } = useTranslation();
  return (
    <Panel title={title} className={className}>
      <p className="text-muted">{t(query.isError ? "common.unknown" : "common.loading")}</p>
    </Panel>
  );
}

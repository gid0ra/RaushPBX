import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { ApiError, apiGet, type Health } from "../api/client";
import { type ExtensionState, extensionsApi } from "../api/extensions";
import { formatWait, type MemberState, queuesApi } from "../api/queues";
import { statusApi } from "../api/status";
import { trunksApi } from "../api/trunks";
import { Dot, EmptyNote } from "../components/Form";
import { longDate } from "../format";
import { Attention } from "./dashboard/Attention";
import { HoursChart } from "./dashboard/HoursChart";
import { LiveCalls } from "./dashboard/LiveCalls";
import { Panel, Stat } from "./dashboard/parts";
import { type HealthView, ServerPanel } from "./dashboard/ServerPanel";
import { TrunkStateLabel } from "./trunks/TrunksPage";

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

const MEMBER_DOT: Record<MemberState, string> = {
  available: "bg-good",
  ringing: "bg-info",
  in_call: "bg-warn",
  paused: "bg-off",
  unavailable: "bg-bad",
  unknown: "bg-off",
};

const NONE = "–";

function address(ip: string | null, port: number | null): string {
  if (!ip) return NONE;
  return port ? `${ip}:${port}` : ip;
}

/** At most this many numbers of phones that are offline; the rest is counted. */
const OFFLINE_SHOWN = 4;

export function HomePage() {
  const { t, i18n } = useTranslation();
  const health = useHealth();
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
  const counts = status.data?.extensions;
  const phones = extStatus.data?.items ?? [];
  const registered = phones.filter((e) => e.contacts.length > 0);
  const offline = phones.filter((e) => e.state === "offline" || e.state === "unreachable").map((e) => e.number);
  const offlineList = offline.slice(0, OFFLINE_SHOWN);

  return (
    <section className="space-y-5">
      <header>
        <h1 className="text-2xl font-bold">{t("dashboard.title")}</h1>
        {c && <p className="text-muted">{longDate(c.day, i18n.language)}</p>}
      </header>

      <div className="flex flex-wrap gap-px overflow-hidden rounded-lg border border-line bg-line">
        <Stat
          testId="card-talking"
          title={t("dashboard.talking")}
          value={calls ? num(talking.length) : NOT_KNOWN}
          tone={talking.length > 0 ? "text-accent" : ""}
        >
          {talking.length > 0 &&
            t("dashboard.talkingWhere", {
              outside: num(talking.length - talkingInside),
              inside: num(talkingInside),
            })}
        </Stat>
        <Stat
          testId="card-waiting"
          title={t("dashboard.waiting")}
          value={queuesKnown ? num(waiting) : NOT_KNOWN}
          tone={waiting > 0 ? "text-warn" : ""}
        >
          {waiting > 0 && t("dashboard.queueLongest", { time: formatWait(longest) })}
        </Stat>
        <Stat testId="card-calls" title={t("dashboard.callsToday")} value={c ? num(c.total) : NOT_KNOWN}>
          {c && (
            <>
              <p>{t("dashboard.callsAnswered", { count: c.answered, n: num(c.answered) })}</p>
              <p>
                {t("dashboard.callsWhere", {
                  inbound: num(c.inbound),
                  outbound: num(c.outbound),
                  internal: num(c.internal),
                })}
              </p>
              {c.service > 0 && <p>{t("dashboard.callsService", { count: c.service, n: num(c.service) })}</p>}
            </>
          )}
        </Stat>
        <Stat
          testId="card-missed"
          title={t("dashboard.missed")}
          value={c ? num(c.inbound_missed) : NOT_KNOWN}
          tone={c && c.inbound_missed > 0 ? "text-bad" : ""}
        >
          {t("dashboard.missedNote")}
        </Stat>
        <Stat
          testId="card-extensions"
          title={t("dashboard.extensions")}
          value={counts?.online != null ? num(counts.online) : NOT_KNOWN}
          of={counts?.online != null ? t("dashboard.of", { total: num(counts.enabled) }) : undefined}
        >
          {offline.length > 0 && (
            <p>
              {t("dashboard.offline", {
                count: offline.length,
                list: offlineList.join(t("dashboard.listSeparator")),
                context: offline.length > OFFLINE_SHOWN ? "more" : undefined,
                more: num(offline.length - OFFLINE_SHOWN),
              })}
            </p>
          )}
          {counts && <p>{t("dashboard.totalExtensions", { count: counts.total })}</p>}
        </Stat>
      </div>

      <div className="grid gap-5 lg:grid-cols-5">
        {c ? (
          <HoursChart today={c} />
        ) : (
          <Panel title={t("dashboard.hours")} className="lg:col-span-3">
            <p className="text-muted">{t(todayCalls.isError ? "common.unknown" : "common.loading")}</p>
          </Panel>
        )}
        <Attention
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

      <LiveCalls calls={calls} loading={liveCalls.isPending} />

      <div className="grid gap-5 lg:grid-cols-2">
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

      {queues.length > 0 && (
        <Panel title={t("dashboard.queues")} testId="queues">
        <ul className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {queues.map((q) => (
            <li
              key={q.number}
              data-testid={`queue-status-${q.number}`}
              className="space-y-2 rounded-md bg-canvas p-3"
            >
              <p className="font-medium">{t("dashboard.queueTitle", { name: q.name, number: q.number })}</p>
              <p className={q.waiting > 0 ? "font-semibold text-warn" : "text-sm"}>
                {t("dashboard.queueWaiting", { count: q.waiting, n: num(q.waiting) })}
                {q.longest_wait_seconds != null && (
                  <span className="ms-2 text-sm font-normal">
                    {t("dashboard.queueLongest", { time: formatWait(q.longest_wait_seconds) })}
                  </span>
                )}
              </p>
              <p className="text-xs text-muted">
                {t("dashboard.queueCounts", { completed: num(q.completed), abandoned: num(q.abandoned) })}
              </p>
              <ul className="space-y-1 text-sm">
                {q.members.map((m) => (
                  <li key={m.number} data-testid={`queue-member-${q.number}-${m.number}`} className="flex items-center gap-2">
                    <Dot className={MEMBER_DOT[m.state]} />
                    <span className="font-mono" dir="ltr">
                      {m.number}
                    </span>
                    {m.display_name && <span className="truncate">{m.display_name}</span>}
                    <span className="ms-auto text-xs text-muted">{t(`queues.member.${m.state}`)}</span>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
        </Panel>
      )}

      <Panel title={t("dashboard.registered")}>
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

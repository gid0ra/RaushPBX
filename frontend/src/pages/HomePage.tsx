import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, apiGet, type Health } from "../api/client";
import { callRecordsApi, emptyFilters } from "../api/callRecords";
import { type ExtensionState, extensionsApi } from "../api/extensions";
import { formatWait, type MemberState, queuesApi } from "../api/queues";
import { trunksApi } from "../api/trunks";
import { BackupNotice } from "./BackupNotice";
import { UpdateNotice } from "./UpdateNotice";
import { CertificateNotice } from "./CertificateNotice";
import { TrunkStateLabel } from "./trunks/TrunksPage";

/** The dashboard refreshes this often; the API caches Asterisk answers for 5 s as well. */
export const REFRESH_MS = 5_000;

type AsteriskState = "up" | "down" | "unconfigured";

type Status = {
  asterisk: {
    state: AsteriskState;
    version: string | null;
    started_at: string | null;
    uptime_seconds: number | null;
  };
  extensions: { total: number; enabled: number; online: number | null };
};

type HealthView = "checking" | "ok" | "degraded" | "unreachable";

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

const HEALTH_DOT: Record<HealthView, string> = {
  checking: "bg-slate-400",
  ok: "bg-emerald-500",
  degraded: "bg-amber-500",
  unreachable: "bg-red-500",
};

const ASTERISK_DOT: Record<AsteriskState, string> = {
  up: "bg-emerald-500",
  down: "bg-red-500",
  unconfigured: "bg-slate-400",
};

const STATE_DOT: Partial<Record<ExtensionState, string>> = {
  online: "bg-emerald-500",
  unreachable: "bg-amber-500",
};

const MEMBER_DOT: Record<MemberState, string> = {
  available: "bg-emerald-500",
  ringing: "bg-sky-500",
  in_call: "bg-amber-500",
  paused: "bg-slate-400",
  unavailable: "bg-red-500",
  unknown: "bg-slate-300",
};

const NONE = "–";

function address(ip: string | null, port: number | null): string {
  if (!ip) return NONE;
  return port ? `${ip}:${port}` : ip;
}

/** Uptime split into days, hours and minutes for a translated sentence. */
export function splitUptime(seconds: number): { d: number; h: number; m: number } {
  const s = Math.max(0, Math.floor(seconds));
  return { d: Math.floor(s / 86400), h: Math.floor((s % 86400) / 3600), m: Math.floor((s % 3600) / 60) };
}

function Card({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <div
      data-testid={testId}
      className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800"
    >
      <h2 className="text-sm font-semibold text-slate-500 dark:text-slate-400">{title}</h2>
      <div className="mt-2 space-y-1">{children}</div>
    </div>
  );
}

function Dot({ className }: { className: string }) {
  return <span aria-hidden="true" className={`inline-block size-3 rounded-full ${className}`} />;
}

export function HomePage() {
  const { t, i18n } = useTranslation();
  const health = useHealth();
  const status = useQuery({
    queryKey: ["status"],
    queryFn: () => apiGet<Status>("/status"),
    refetchInterval: REFRESH_MS,
  });
  const extStatus = useQuery({
    queryKey: ["extensions", "status"],
    queryFn: extensionsApi.status,
    refetchInterval: REFRESH_MS,
  });

  const trunkStatus = useQuery({
    queryKey: ["trunks", "status"],
    queryFn: trunksApi.status,
    refetchInterval: REFRESH_MS,
  });

  const queueStatus = useQuery({
    queryKey: ["queues", "status"],
    queryFn: queuesApi.status,
    refetchInterval: REFRESH_MS,
  });
  const queues = queueStatus.data?.items ?? [];

  // Today in the browser's time zone; the filter is rebuilt each render, so it moves to the next
  // day after midnight.
  const today = emptyFilters();
  const calls = useQuery({
    queryKey: ["cdr", "summary", "today", today.dayFrom],
    queryFn: () => callRecordsApi.summary(today),
    refetchInterval: REFRESH_MS,
  });
  const c = calls.data;

  const a = status.data?.asterisk;
  const counts = status.data?.extensions;
  const registered = (extStatus.data?.items ?? []).filter((e) => e.contacts.length > 0);
  const num = (n: number) => n.toLocaleString(i18n.language);
  const uptime = a?.uptime_seconds != null ? splitUptime(a.uptime_seconds) : null;

  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-bold">{t("dashboard.title")}</h1>
      <CertificateNotice />
      <BackupNotice />
      <UpdateNotice />

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        <Card title={t("dashboard.asterisk")} testId="card-asterisk">
          <p className="flex items-center gap-2 font-semibold">
            <Dot className={a ? ASTERISK_DOT[a.state] : "bg-slate-400"} />
            {a ? t(`system.state.${a.state}`) : t("common.loading")}
          </p>
          {a?.version && (
            <p className="text-sm text-slate-600 dark:text-slate-300">
              {t("system.version")}: <span dir="ltr">{a.version}</span>
            </p>
          )}
          {uptime && (
            <p className="text-sm text-slate-600 dark:text-slate-300">
              {t("dashboard.uptime", { d: num(uptime.d), h: num(uptime.h), m: num(uptime.m) })}
            </p>
          )}
        </Card>

        <Card title={t("dashboard.extensions")} testId="card-extensions">
          {counts ? (
            <>
              <p className="text-2xl font-bold">
                {counts.online == null
                  ? t("common.unknown")
                  : t("dashboard.onlineOf", { online: num(counts.online), enabled: num(counts.enabled) })}
              </p>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                {t("dashboard.totalExtensions", { count: counts.total })}
              </p>
            </>
          ) : (
            <p>{t("common.loading")}</p>
          )}
        </Card>

        <Card title={t("dashboard.callsToday")} testId="card-calls">
          {c ? (
            <>
              <p className="text-2xl font-bold">{num(c.total)}</p>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                {t("dashboard.callsAnswered", { count: c.answered, n: num(c.answered) })}
              </p>
              <p className="text-sm text-slate-600 dark:text-slate-300">
                {t("dashboard.callsOutside", { inbound: num(c.inbound), outbound: num(c.outbound) })}
              </p>
              {c.inbound_missed > 0 && (
                <p className="text-sm text-amber-700 dark:text-amber-400">
                  {t("dashboard.callsMissed", { count: c.inbound_missed, n: num(c.inbound_missed) })}
                </p>
              )}
            </>
          ) : (
            <p>{t(calls.isError ? "common.unknown" : "common.loading")}</p>
          )}
        </Card>

        <Card title={t("health.title")} testId="card-health">
          <p className="flex items-center gap-2" data-testid="health">
            <Dot className={HEALTH_DOT[health]} />
            {t(`health.${health}`)}
          </p>
        </Card>
      </div>

      <div className="space-y-2" data-testid="trunks">
        <h2 className="text-lg font-semibold">{t("dashboard.trunks")}</h2>
        {trunkStatus.isPending ? (
          <p>{t("common.loading")}</p>
        ) : !trunkStatus.data?.items.length ? (
          <p className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-slate-500 dark:border-slate-600">
            {t("dashboard.noTrunks")}
          </p>
        ) : (
          <ul className="grid gap-3 md:grid-cols-3">
            {trunkStatus.data.items.map((tr) => (
              <li
                key={tr.name}
                data-testid={`trunk-status-${tr.name}`}
                className="rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800"
              >
                <p className="font-medium">{tr.label}</p>
                <p className="text-sm">
                  <TrunkStateLabel state={tr.state} />
                </p>
                {tr.rtt_ms != null && (
                  <p className="text-xs text-slate-500">
                    {t("dashboard.ms", {
                      ms: tr.rtt_ms.toLocaleString(i18n.language, { maximumFractionDigits: 1 }),
                    })}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {queues.length > 0 && (
        <div className="space-y-2" data-testid="queues">
          <h2 className="text-lg font-semibold">{t("dashboard.queues")}</h2>
          <ul className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {queues.map((q) => (
              <li
                key={q.number}
                data-testid={`queue-status-${q.number}`}
                className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-800"
              >
                <p className="font-medium">{t("dashboard.queueTitle", { name: q.name, number: q.number })}</p>
                <p className={q.waiting > 0 ? "font-semibold text-amber-700 dark:text-amber-400" : "text-sm"}>
                  {t("dashboard.queueWaiting", { count: q.waiting, n: num(q.waiting) })}
                  {q.longest_wait_seconds != null && (
                    <span className="ms-2 text-sm font-normal">
                      {t("dashboard.queueLongest", { time: formatWait(q.longest_wait_seconds) })}
                    </span>
                  )}
                </p>
                <p className="text-xs text-slate-500">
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
                      <span className="ms-auto text-xs text-slate-500">{t(`queues.member.${m.state}`)}</span>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-2">
        <h2 className="text-lg font-semibold">{t("dashboard.registered")}</h2>
        {extStatus.isPending ? (
          <p>{t("common.loading")}</p>
        ) : registered.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-slate-500 dark:border-slate-600">
            {t("dashboard.noneRegistered")}
          </p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
            <table className="w-full text-sm" data-testid="registered">
              <thead className="bg-slate-50 text-slate-600 dark:bg-slate-900 dark:text-slate-300">
                <tr>
                  <th className="p-3 text-start">{t("extensions.number")}</th>
                  <th className="p-3 text-start">{t("extensions.name")}</th>
                  <th className="p-3 text-start">{t("extensions.status")}</th>
                  <th className="p-3 text-start">{t("dashboard.ip")}</th>
                  <th className="p-3 text-start">{t("dashboard.userAgent")}</th>
                  <th className="p-3 text-start">{t("dashboard.latency")}</th>
                </tr>
              </thead>
              <tbody>
                {registered.flatMap((e) =>
                  e.contacts.map((c, i) => (
                    <tr
                      key={`${e.number}-${i}`}
                      data-testid={`reg-${e.number}`}
                      className="border-t border-slate-200 dark:border-slate-700"
                    >
                      <td className="p-3 font-mono" dir="ltr">
                        <span className="block text-start">{e.number}</span>
                      </td>
                      <td className="p-3">{e.display_name}</td>
                      <td className="p-3">
                        <span className="inline-flex items-center gap-2">
                          <Dot className={STATE_DOT[e.state] ?? "bg-slate-400"} />
                          {t(`extensions.state.${e.state}`)}
                        </span>
                      </td>
                      <td className="p-3" dir="ltr">
                        <span className="block text-start">
                          {address(c.ip, c.port)}
                        </span>
                      </td>
                      <td className="p-3" dir="ltr">
                        <span className="block text-start">{c.user_agent ?? NONE}</span>
                      </td>
                      <td className="p-3">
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
        <p className="text-xs text-slate-500">{t("dashboard.refreshNote")}</p>
      </div>
    </section>
  );
}

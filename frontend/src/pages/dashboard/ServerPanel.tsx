import { useTranslation } from "react-i18next";

import type { AsteriskState, ServerState, Status } from "../../api/status";
import { Dot } from "../../components/Form";
import { formatGb } from "../../format";
import { Panel } from "./parts";

export type HealthView = "checking" | "ok" | "degraded" | "unreachable";

const HEALTH_DOT: Record<HealthView, string> = {
  checking: "bg-off",
  ok: "bg-good",
  degraded: "bg-warn",
  unreachable: "bg-bad",
};

const ASTERISK_DOT: Record<AsteriskState, string> = {
  up: "bg-good",
  down: "bg-bad",
  unconfigured: "bg-off",
};

const LEVEL = { ok: "bg-accent", warning: "bg-warn", critical: "bg-bad" };

/** Uptime split into days, hours and minutes for a translated sentence. */
export function splitUptime(seconds: number): { d: number; h: number; m: number } {
  const s = Math.max(0, Math.floor(seconds));
  return { d: Math.floor(s / 86400), h: Math.floor((s % 86400) / 3600), m: Math.floor((s % 3600) / 60) };
}

function Meter({
  label,
  percent,
  detail,
  fill = LEVEL.ok,
  testId,
}: {
  label: string;
  /** null = not known: no bar and no 0. */
  percent: number | null;
  detail?: string;
  fill?: string;
  testId: string;
}) {
  const { t, i18n } = useTranslation();
  const value =
    percent == null
      ? t("common.unknown")
      : (percent / 100).toLocaleString(i18n.language, { style: "percent", maximumFractionDigits: 0 });
  return (
    <div data-testid={testId}>
      <div className="flex justify-between gap-2">
        <span>{label}</span>
        <span className="font-semibold">{value}</span>
      </div>
      <div aria-hidden="true" className="mt-1 h-2 overflow-hidden rounded-full bg-key">
        {percent != null && <div className={`h-full rounded-full ${fill}`} style={{ width: `${percent}%` }} />}
      </div>
      {detail && <p className="mt-1 text-[0.8125rem] text-muted">{detail}</p>}
    </div>
  );
}

export function ServerPanel({
  server,
  asterisk,
  health,
}: {
  server: ServerState | undefined;
  asterisk: Status["asterisk"] | undefined;
  health: HealthView;
}) {
  const { t, i18n } = useTranslation();
  const num = (n: number) => n.toLocaleString(i18n.language);
  const gb = (bytes: number) => formatGb(bytes, i18n.language);
  const uptime = asterisk?.uptime_seconds != null ? splitUptime(asterisk.uptime_seconds) : null;
  const { memory, disk } = server ?? { memory: null, disk: null };

  return (
    <Panel title={t("dashboard.server")} testId="server">
      <div className="space-y-1">
        <div data-testid="card-asterisk">
          <p className="flex flex-wrap items-center gap-x-2">
            <Dot className={asterisk ? ASTERISK_DOT[asterisk.state] : "bg-off"} />
            <span className="font-medium">{t("dashboard.asterisk")}</span>
            <span>{asterisk ? t(`system.state.${asterisk.state}`) : t("common.loading")}</span>
            {asterisk?.version && (
              <span className="text-muted" dir="ltr">
                {asterisk.version}
              </span>
            )}
          </p>
          {uptime && (
            <p className="ps-4.5 text-[0.8125rem] text-muted">
              {t("dashboard.uptime", { d: num(uptime.d), h: num(uptime.h), m: num(uptime.m) })}
            </p>
          )}
        </div>
        <p className="flex items-center gap-2" data-testid="health">
          <Dot className={HEALTH_DOT[health]} />
          {t(`health.${health}`)}
        </p>
      </div>
      <Meter
        testId="server-cpu"
        label={t("dashboard.cpu")}
        percent={server?.cpu_percent ?? null}
        detail={
          server?.cpu_count != null
            ? t("dashboard.cores", { count: server.cpu_count, n: num(server.cpu_count) })
            : undefined
        }
      />
      <Meter
        testId="server-memory"
        label={t("dashboard.memory")}
        percent={memory ? (memory.used / memory.total) * 100 : null}
        detail={memory ? t("dashboard.usedOf", { used: gb(memory.used), total: gb(memory.total) }) : undefined}
      />
      <Meter
        testId="server-disk"
        label={t("dashboard.disk")}
        percent={disk?.percent ?? null}
        fill={LEVEL[disk?.level ?? "ok"]}
        detail={disk ? t("dashboard.freeOf", { free: gb(disk.free), total: gb(disk.total) }) : undefined}
      />
    </Panel>
  );
}

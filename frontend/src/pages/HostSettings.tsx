import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { apiGet, apiPost } from "../api/client";
import { btn } from "../components/Dialog";
import { ErrorAlert, Ltr } from "../components/Form";
import { splitUptime } from "./HomePage";

type Host = { available: boolean; commands: string[] };
type HostInfo = {
  hostname: string;
  os: string;
  kernel: string;
  uptime_seconds: number;
  disk_total_bytes: number;
  disk_free_bytes: number;
  reboot_required: boolean;
};

const HOST_ERRORS = ["host.unavailable", "host.command_failed", "auth.forbidden"] as const;
const GB = 1024 ** 3;

/** Admin: functions on the server itself, through the optional host service. */
export function HostSettings() {
  const { t, i18n } = useTranslation();
  const host = useQuery({ queryKey: ["host"], queryFn: () => apiGet<Host>("/host") });
  const info = useMutation({ mutationFn: () => apiPost<HostInfo>("/host/info") });
  const gb = (bytes: number) => (bytes / GB).toLocaleString(i18n.language, { maximumFractionDigits: 1 });
  if (!host.data) return null;

  return (
    <div
      data-testid="host"
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800"
    >
      <h2 className="text-lg font-semibold">{t("system.host.title")}</h2>
      {!host.data.available ? (
        <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.host.unavailable")}</p>
      ) : (
        <>
          <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.host.intro")}</p>
          <button type="button" className={btn.secondary} disabled={info.isPending} onClick={() => info.mutate()}>
            {info.isPending ? t("common.loading") : t("system.host.show")}
          </button>
          {info.isError && <ErrorAlert error={info.error} known={HOST_ERRORS} />}
          {info.data && (
            <dl className="grid gap-3 sm:grid-cols-2">
              <dt className="text-slate-500">{t("system.host.name")}</dt>
              <dd>
                <Ltr>{info.data.hostname}</Ltr>
              </dd>
              <dt className="text-slate-500">{t("system.host.os")}</dt>
              <dd>
                <Ltr>{info.data.os}</Ltr>
                <Ltr className="text-sm text-slate-500">{info.data.kernel}</Ltr>
              </dd>
              <dt className="text-slate-500">{t("system.host.running")}</dt>
              <dd>{t("dashboard.uptime", splitUptime(info.data.uptime_seconds))}</dd>
              <dt className="text-slate-500">{t("system.host.disk")}</dt>
              <dd>
                {t("system.host.diskFree", {
                  free: gb(info.data.disk_free_bytes),
                  total: gb(info.data.disk_total_bytes),
                })}
              </dd>
              <dt className="text-slate-500">{t("system.host.reboot")}</dt>
              <dd>{t(info.data.reboot_required ? "system.host.rebootNeeded" : "system.host.rebootNotNeeded")}</dd>
            </dl>
          )}
        </>
      )}
    </div>
  );
}

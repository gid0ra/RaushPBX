import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { apiGet, apiPost, errorKey } from "../api/client";
import { BackupSettings } from "./BackupSettings";
import { CallRecordSettings } from "./CallRecordSettings";
import { CertificateSettings } from "./CertificateSettings";
import { HostSettings } from "./HostSettings";
import { NetworkSettings } from "./NetworkSettings";
import { NetworksSettings } from "./NetworksSettings";
import { UpdateSettings } from "./UpdateSettings";

type Status = {
  asterisk: {
    state: "up" | "down" | "unconfigured";
    version: string | null;
    started_at: string | null;
    last_reload_at: string | null;
  };
  extensions: { total: number; enabled: number; online: number | null };
};

type ApplyResult = { status: "applied" | "unchanged"; extensions: number };

const APPLY_ERRORS = [
  "asterisk.apply_busy",
  "asterisk.apply_failed",
  "asterisk.apply_rolled_back",
  "asterisk.not_configured",
] as const;

/** Admin only: Asterisk state and a manual "apply configuration" action. */
export function SystemPage() {
  const { t, i18n } = useTranslation();
  const status = useQuery({
    queryKey: ["status"],
    queryFn: () => apiGet<Status>("/status"),
    refetchInterval: 10_000,
  });
  const apply = useMutation({
    mutationFn: () => apiPost<ApplyResult>("/asterisk/apply?force=true"),
    onSuccess: () => void status.refetch(),
  });
  const fmt = (iso: string | null) =>
    iso ? new Date(iso).toLocaleString(i18n.language) : t("common.unknown");
  const a = status.data?.asterisk;

  return (
    <section className="space-y-6">
      <h1 className="text-2xl font-bold">{t("system.title")}</h1>
      <dl className="grid gap-3 rounded-lg border border-slate-200 bg-white p-4 sm:grid-cols-2 dark:border-slate-700 dark:bg-slate-800">
        <dt className="text-slate-500">{t("system.asterisk")}</dt>
        <dd data-testid="asterisk-state">{a ? t(`system.state.${a.state}`) : t("common.loading")}</dd>
        <dt className="text-slate-500">{t("system.version")}</dt>
        <dd dir="ltr" className="text-start">{a?.version ?? t("common.unknown")}</dd>
        <dt className="text-slate-500">{t("system.startedAt")}</dt>
        <dd>{fmt(a?.started_at ?? null)}</dd>
        <dt className="text-slate-500">{t("system.lastReload")}</dt>
        <dd>{fmt(a?.last_reload_at ?? null)}</dd>
      </dl>
      <div className="space-y-2">
        <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.applyHelp")}</p>
        <button
          type="button"
          onClick={() => apply.mutate()}
          disabled={apply.isPending}
          className="rounded-md bg-teal-700 px-4 py-2 font-semibold text-white hover:bg-teal-800 disabled:opacity-60"
        >
          {apply.isPending ? t("system.applying") : t("system.apply")}
        </button>
        {apply.isSuccess && (
          <p role="status" className="text-emerald-700 dark:text-emerald-400">
            {t("system.applied", { count: apply.data.extensions })}
          </p>
        )}
        {apply.isError && (
          <p role="alert" className="text-red-700 dark:text-red-400">
            {t(errorKey(apply.error, APPLY_ERRORS))}
          </p>
        )}
      </div>
      <UpdateSettings />
      <NetworksSettings />
      <CertificateSettings />
      <BackupSettings />
      <NetworkSettings />
      <CallRecordSettings />
      <HostSettings />
    </section>
  );
}

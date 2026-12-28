import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { type Update, UPDATE_KEY, updateApi } from "../api/update";
import { btn, Dialog } from "../components/Dialog";
import { ErrorAlert, Ltr } from "../components/Form";

const ERRORS = ["host.unavailable", "host.command_failed", "auth.forbidden"] as const;
const UNAVAILABLE = ["no_service", "not_installed", "no_keys", "managed_by_git"];
const STEPS = ["prepare", "switch", "check", "commit", "rollback"];
const REASONS = [
  "check_failed",
  "command_failed",
  "download_failed",
  "interrupted",
  "no_space",
  "not_healthy",
  "not_signed",
  "not_supported",
  "not_trusted",
];

/** The new panel has other files, so the page is loaded again. An object, so that tests can watch it. */
export const page = { reload: () => window.location.reload() };

const oneOf = (known: string[], value: string | null) => (value && known.includes(value) ? value : "other");

/** Admin: shows a new release, installs it on request and follows the update through the restart. */
export function UpdateSettings() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const query = useQuery({
    queryKey: UPDATE_KEY,
    queryFn: updateApi.get,
    retry: false,
    // The panel itself restarts during an update: keep asking, also after an error.
    refetchInterval: (q) => (q.state.data?.running ? 3000 : false),
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: UPDATE_KEY });
  const check = useMutation({ mutationFn: updateApi.check, onSuccess: refresh });
  const first = useRef<string | null>(null);
  const data = query.data;

  useEffect(() => {
    if (!data) return;
    first.current ??= data.version;
    if (!data.running && data.version !== first.current) page.reload();
  }, [data]);

  if (!data) return null;
  return (
    <div
      data-testid="update"
      className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800"
    >
      <h2 className="text-lg font-semibold">{t("system.update.title")}</h2>
      <p>
        {t("system.update.installed")} <Ltr>{data.version}</Ltr>
      </p>
      {data.unavailable ? (
        <p className="text-sm text-slate-600 dark:text-slate-300">
          {t(`system.update.unavailable.${oneOf(UNAVAILABLE, data.unavailable)}`)}
        </p>
      ) : data.running ? (
        <Progress data={data} away={query.isError} />
      ) : (
        <>
          <LastResult data={data} />
          {data.latest ? (
            <div className="space-y-3">
              <p className="font-semibold">{t("system.update.new", { version: data.latest.version })}</p>
              {data.latest.notes && (
                <pre
                  dir="auto"
                  className="max-h-64 overflow-auto rounded bg-slate-100 p-3 font-sans text-sm whitespace-pre-wrap dark:bg-slate-900"
                >
                  {data.latest.notes}
                </pre>
              )}
              <button type="button" className={btn.primary} onClick={() => setAsking(true)}>
                {t("system.update.install")}
              </button>
            </div>
          ) : (
            data.checked && !data.check_error && <p>{t("system.update.none")}</p>
          )}
          {data.check_error && (
            <p role="alert" className="text-red-700 dark:text-red-400">
              {t(`system.update.reason.${oneOf(REASONS, data.check_error)}`)}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className={btn.secondary} disabled={check.isPending} onClick={() => check.mutate()}>
              {t("system.update.check")}
            </button>
            {data.checked && (
              <span className="text-sm text-slate-500">
                {t("system.update.checked", {
                  time: new Date(data.checked * 1000).toLocaleString(i18n.language),
                })}
              </span>
            )}
          </div>
          {check.isError && <ErrorAlert error={check.error} known={ERRORS} />}
        </>
      )}
      {asking && data.latest && (
        <InstallDialog version={data.latest.version} onClose={() => setAsking(false)} onStarted={refresh} />
      )}
    </div>
  );
}

function Progress({ data, away }: { data: Update; away: boolean }) {
  const { t } = useTranslation();
  const updating = STEPS.includes(data.state ?? "");
  return (
    <div role="status" className="space-y-2">
      <p className="font-semibold">
        {updating ? t("system.update.running", { version: data.target }) : t("system.update.waiting")}
      </p>
      {updating && <p>{t(`system.update.step.${data.state}`)}</p>}
      {away && <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.update.away")}</p>}
    </div>
  );
}

function LastResult({ data }: { data: Update }) {
  const { t } = useTranslation();
  if (data.state === "done" && data.target === data.version) {
    return (
      <p role="status" className="text-emerald-700 dark:text-emerald-400">
        {t("system.update.done", { version: data.version })}
      </p>
    );
  }
  if (data.state !== "failed" && data.state !== "rolled_back") return null;
  return (
    <div role="alert" className="space-y-1 rounded-md bg-red-50 p-3 text-red-800 dark:bg-red-900/30 dark:text-red-200">
      <p className="font-semibold">{t(`system.update.${data.state}`, { version: data.target })}</p>
      <p>{t(`system.update.reason.${oneOf(REASONS, data.error)}`)}</p>
      {data.detail && <Ltr className="text-sm break-words">{data.detail}</Ltr>}
    </div>
  );
}

function InstallDialog({
  version,
  onClose,
  onStarted,
}: {
  version: string;
  onClose: () => void;
  onStarted: () => Promise<void>;
}) {
  const { t } = useTranslation();
  // The number of calls is asked again while the dialog is open.
  const calls = useQuery({ queryKey: UPDATE_KEY, queryFn: updateApi.get, refetchInterval: 5000 }).data?.active_calls;
  const install = useMutation({
    mutationFn: () => updateApi.install(version),
    onSuccess: async () => {
      await onStarted();
      onClose();
    },
  });
  return (
    <Dialog
      title={t("system.update.confirmTitle", { version })}
      onClose={onClose}
      footer={
        <>
          <button type="button" className={btn.secondary} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="button" className={btn.primary} disabled={install.isPending} onClick={() => install.mutate()}>
            {t(calls ? "system.update.installAnyway" : "system.update.install")}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        {!!calls && (
          <p role="alert" className="rounded-md bg-amber-100 p-3 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100">
            {t("system.update.activeCalls", { count: calls })}
          </p>
        )}
        {calls === null && <p>{t("system.update.callsUnknown")}</p>}
        <p>{t("system.update.confirm")}</p>
        {install.isError && <ErrorAlert error={install.error} known={ERRORS} />}
      </div>
    </Dialog>
  );
}

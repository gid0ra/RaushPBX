import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import { SETUP_KEY, setupApi } from "../api/setup";
import { btn, inputClass } from "../components/Dialog";
import { ErrorAlert, Field } from "../components/Form";
import { BACKUP_ERRORS } from "./backupErrors";

const ERRORS = [...BACKUP_ERRORS, "setup.done", "setup.wrong_code", "auth.too_many_attempts"] as const;
const FILE_ID = "setup-file";
const PASS_ID = "setup-passphrase";
const POLL_MS = 2000;

/** Setup wizard: take everything from a backup instead of answering the questions. */
export function SetupRestore({ code, onBack }: { code: string; onBack: () => void }) {
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [passphrase, setPassphrase] = useState("");
  const [attempt, setAttempt] = useState(0);
  const start = useMutation({
    mutationFn: async (chosen: File) => {
      const { name } = await setupApi.upload(code, chosen);
      await setupApi.restore(code, name, passphrase);
    },
  });
  const started = start.isSuccess;
  // The API starts again at the end, so an error in between is normal.
  const state = useQuery({
    queryKey: [...SETUP_KEY, "restore", attempt],
    queryFn: setupApi.state,
    enabled: started,
    refetchInterval: ({ state: { data } }) => (data && !data.restoring ? false : POLL_MS),
    gcTime: 0,
  });
  const ended = started && state.data && !state.data.restoring ? state.data : null;
  const done = ended?.needed === false;
  const failed = ended?.needed ? (ended.restore_error ?? "backup.restore_failed") : null;

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setAttempt(attempt + 1);
    start.mutate(file);
  }

  if (done)
    return (
      <div className="space-y-4">
        <p role="status">{t("setup.restore.done")}</p>
        {/* A full page load: the certificate may be another one now. */}
        <a href="/login" className={`inline-block ${btn.primary}`}>
          {t("login.submit")}
        </a>
      </div>
    );

  const busy = start.isPending || (started && !failed);
  const error = start.error ?? (failed ? new ApiError(500, failed, "") : null);
  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      <p className="text-sm text-slate-600 dark:text-slate-300">{t("setup.restore.help")}</p>
      {!busy && error && <ErrorAlert error={error} known={ERRORS} />}
      {busy && <p role="status">{t(started ? "setup.restore.running" : "system.backup.restore.uploading")}</p>}
      <Field id={FILE_ID} label={t("setup.restore.file")}>
        <input
          id={FILE_ID}
          type="file"
          className={inputClass}
          disabled={busy}
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </Field>
      <Field id={PASS_ID} label={t("system.backup.restore.passphrase")}>
        <input
          id={PASS_ID}
          type="password"
          dir="ltr"
          autoComplete="off"
          className={inputClass}
          disabled={busy}
          value={passphrase}
          onChange={(e) => setPassphrase(e.target.value)}
        />
      </Field>
      <div className="flex justify-between gap-2">
        <button type="button" className={btn.secondary} disabled={busy} onClick={onBack}>
          {t("setup.back")}
        </button>
        <button type="submit" className={btn.primary} disabled={busy || !file || !passphrase}>
          {t("system.backup.restore.button")}
        </button>
      </div>
    </form>
  );
}

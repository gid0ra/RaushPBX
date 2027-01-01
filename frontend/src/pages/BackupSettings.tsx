import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import { type BackupFile, type Backups, BACKUPS_KEY, backupsApi, backupUrl } from "../api/backups";
import { useAuth } from "../auth";
import { ConfirmDelete } from "../components/ConfirmDelete";
import { btn, Dialog, inputClass } from "../components/Dialog";
import { card, ErrorAlert, Field, Ltr, note, rowClass, tableWrap, theadClass } from "../components/Form";
import { formatGb, formatTime } from "../format";
import { BACKUP_ERRORS } from "./backupErrors";
import { BackupTargetForm } from "./BackupTargetForm";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const MIN_PASSPHRASE = 12;
const TIME_ID = "backup-time";
const DAY_ID = "backup-day";
const PASS_ID = "backup-passphrase";
const RESTORE_ID = "restore-passphrase";
const AGAIN_ID = "backup-passphrase-again";
const POLL_MS = 2000;

/** Admin: make and download backups, and the schedule. */
export function BackupSettings() {
  const { t } = useTranslation();
  const { data } = useQuery({
    queryKey: BACKUPS_KEY,
    queryFn: backupsApi.get,
    refetchInterval: (query) => (query.state.data?.running ? POLL_MS : false),
  });
  if (!data) return null;
  return (
    <div
      data-testid="backups"
      className={`${card} space-y-4 p-5`}
    >
      <h2 className="text-lg font-semibold">{t("system.backup.title")}</h2>
      <p className="text-sm text-ink2">{t("system.backup.help")}</p>
      {data.available ? (
        <>
          <Files data={data} />
          <SettingsForm data={data} />
          <BackupTargetForm key={JSON.stringify(data.target)} data={data} />
        </>
      ) : (
        <p className="text-warn">{t("errors.backup.no_directory")}</p>
      )}
    </div>
  );
}

function Files({ data }: { data: Backups }) {
  const { can } = useAuth();
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [deleting, setDeleting] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: backupsApi.create,
    onSuccess: (next) => queryClient.setQueryData(BACKUPS_KEY, next),
  });
  const [restoring, setRestoring] = useState<BackupFile | null>(null);
  const upload = useMutation({
    mutationFn: backupsApi.upload,
    onSuccess: (next) => queryClient.setQueryData(BACKUPS_KEY, next),
  });
  const when = (iso: string) => formatTime(iso, i18n.language);
  const size = (bytes: number) =>
    t("system.backup.megabytes", {
      size: (bytes / 1e6).toLocaleString(i18n.language, { maximumFractionDigits: 1 }),
    });

  return (
    <>
      {data.restoring && (
        <p role="status" className={note.info}>
          {t("system.backup.restore.running")}
        </p>
      )}
      {!data.running && data.restore_error && data.restore_at && (
        <div>
          <p className="font-medium">{t("system.backup.restore.failed", { when: when(data.restore_at) })}</p>
          <ErrorAlert error={new ApiError(500, data.restore_error, "")} known={BACKUP_ERRORS} />
        </div>
      )}
      {upload.isError && <ErrorAlert error={upload.error} known={BACKUP_ERRORS} />}
      {!data.running && data.last_error && data.last_at && (
        <div>
          <p className="font-medium">{t("system.backup.lastFailed", { when: when(data.last_at) })}</p>
          <ErrorAlert error={new ApiError(500, data.last_error, "")} known={BACKUP_ERRORS} />
        </div>
      )}
      {!data.running && data.copy_error && data.copy_at && (
        <div>
          <p className="font-medium">{t("system.backup.copyFailed", { when: when(data.copy_at) })}</p>
          <ErrorAlert error={new ApiError(500, data.copy_error, "")} known={BACKUP_ERRORS} />
        </div>
      )}
      {data.problems.includes("overdue") && (
        <p role="alert" className={note.warn}>
          {t("system.backup.overdue")}
        </p>
      )}
      {create.isError && <ErrorAlert error={create.error} known={BACKUP_ERRORS} />}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          className={btn.primary}
          disabled={data.running || create.isPending || !data.passphrase_set}
          onClick={() => create.mutate()}
        >
          {data.running ? t("system.backup.running") : t("system.backup.create")}
        </button>
        <label className={`${btn.secondary} cursor-pointer`}>
          {upload.isPending ? t("system.backup.restore.uploading") : t("system.backup.restore.upload")}
          <input
            type="file"
            className="sr-only"
            disabled={data.running || upload.isPending}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) upload.mutate(file);
            }}
          />
        </label>
        {!data.passphrase_set && <span className="text-sm">{t("system.backup.passphraseFirst")}</span>}
      </div>
      {data.files.length > 0 && (
        <div className={tableWrap}>
          <table className="w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-2 text-start">{t("system.backup.created")}</th>
                <th className="p-2 text-start">{t("system.backup.size")}</th>
                <th className="p-2" />
              </tr>
            </thead>
            <tbody>
              {data.files.map((file) => (
                <tr key={file.name} className={rowClass}>
                  <td className="p-2">{when(file.created)}</td>
                  <td className="p-2">{size(file.size)}</td>
                  <td className="space-x-2 p-2 text-end rtl:space-x-reverse">
                    <a href={backupUrl(file.name)} download className={btn.secondary}>
                      {t("system.backup.download")}
                    </a>
                    {can("backups.restore") && (
                      <button
                        type="button"
                        className={btn.secondary}
                        disabled={data.running}
                        onClick={() => setRestoring(file)}
                      >
                        {t("system.backup.restore.button")}
                      </button>
                    )}
                    <button type="button" className={btn.secondary} onClick={() => setDeleting(file.name)}>
                      {t("common.delete")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-sm text-ink2">
        {t("system.backup.kept", { count: data.keep })}{" "}
        {data.free !== null && t("system.backup.free", { size: size(data.free) })}
      </p>
      {restoring && (
        <RestoreDialog name={restoring.name} when={when(restoring.created)} onClose={() => setRestoring(null)} />
      )}
      {deleting && (
        <ConfirmDelete
          title={t("system.backup.delete")}
          message={t("system.backup.deleteConfirm", { name: deleting })}
          remove={() => backupsApi.remove(deleting)}
          onDone={() => void queryClient.invalidateQueries({ queryKey: BACKUPS_KEY })}
          onClose={() => setDeleting(null)}
          known={BACKUP_ERRORS}
        />
      )}
    </>
  );
}

function RestoreDialog({ name, when, onClose }: { name: string; when: string; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [passphrase, setPassphrase] = useState("");
  const restore = useMutation({
    mutationFn: () => backupsApi.restore(name, passphrase),
    onSuccess: (next) => {
      queryClient.setQueryData(BACKUPS_KEY, next);
      onClose();
    },
  });
  return (
    <Dialog
      title={t("system.backup.restore.title", { when })}
      onClose={onClose}
      footer={
        <>
          <button type="button" className={btn.secondary} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button
            type="button"
            className={btn.danger}
            disabled={restore.isPending || !passphrase}
            onClick={() => restore.mutate()}
          >
            {t("system.backup.restore.confirm")}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        <p>{t("system.backup.restore.warning")}</p>
        <p>{t("system.backup.restore.kept")}</p>
        {restore.isError && <ErrorAlert error={restore.error} known={BACKUP_ERRORS} />}
        <Field id={RESTORE_ID} label={t("system.backup.restore.passphrase")}>
          <input
            id={RESTORE_ID}
            type="password"
            dir="ltr"
            autoComplete="off"
            className={inputClass}
            value={passphrase}
            onChange={(e) => setPassphrase(e.target.value)}
          />
        </Field>
      </div>
    </Dialog>
  );
}

function SettingsForm({ data }: { data: Backups }) {
  const { can } = useAuth();
  const { t, i18n } = useTranslation();
  const [recordings, setRecordings] = useState(data.recordings);
  const queryClient = useQueryClient();
  const [enabled, setEnabled] = useState(data.enabled);
  const [time, setTime] = useState(data.time);
  const [weekday, setWeekday] = useState(data.weekday === null ? "" : String(data.weekday));
  const [passphrase, setPassphrase] = useState("");
  const [again, setAgain] = useState("");
  const [problem, setProblem] = useState<"short" | "different" | null>(null);
  const save = useMutation({
    mutationFn: () =>
      backupsApi.save({
        enabled,
        time,
        weekday: weekday === "" ? null : Number(weekday),
        recordings,
        ...(passphrase ? { passphrase } : {}),
      }),
    onSuccess: (next) => {
      setPassphrase("");
      setAgain("");
      queryClient.setQueryData(BACKUPS_KEY, next);
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const short = passphrase !== "" && passphrase.length < MIN_PASSPHRASE;
    const found = short ? "short" : passphrase !== again ? "different" : null;
    setProblem(found);
    if (!found) save.mutate();
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-3 border-t border-line pt-4">
      <h3 className="font-semibold">{t("system.backup.settings")}</h3>
      {save.isError && <ErrorAlert error={save.error} known={BACKUP_ERRORS} />}
      {save.isSuccess && (
        <p role="status" className="text-good">
          {t("system.backup.saved")}
        </p>
      )}
      {can("backups.restore") && (
        <>
          <p className={`${note.warn} text-sm`}>
            {t("system.backup.passphraseWarning")}
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field
              id={PASS_ID}
              label={t(data.passphrase_set ? "system.backup.passphraseNew" : "system.backup.passphrase")}
              error={problem === "short" ? "errors.backup.passphrase_too_short" : undefined}
            >
              <input
                id={PASS_ID}
                type="password"
                dir="ltr"
                autoComplete="new-password"
                className={inputClass}
                value={passphrase}
                onChange={(e) => setPassphrase(e.target.value)}
              />
            </Field>
            <Field
              id={AGAIN_ID}
              label={t("system.backup.passphraseAgain")}
              error={problem === "different" ? "system.backup.passphraseDifferent" : undefined}
            >
              <input
                id={AGAIN_ID}
                type="password"
                dir="ltr"
                autoComplete="new-password"
                className={inputClass}
                value={again}
                onChange={(e) => setAgain(e.target.value)}
              />
            </Field>
          </div>
        </>
      )}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        {t("system.backup.enabled")}
      </label>
      {enabled && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field id={DAY_ID} label={t("system.backup.day")}>
            <select
              id={DAY_ID}
              className={inputClass}
              value={weekday}
              onChange={(e) => setWeekday(e.target.value)}
            >
              <option value="">{t("system.backup.everyDay")}</option>
              {DAYS.map((day, i) => (
                <option key={day} value={i}>
                  {t(`hours.day.${day}`)}
                </option>
              ))}
            </select>
          </Field>
          <Field id={TIME_ID} label={t("system.backup.time")}>
            <input
              id={TIME_ID}
              type="time"
              dir="ltr"
              required
              className={inputClass}
              value={time}
              onChange={(e) => setTime(e.target.value)}
            />
            <Ltr className="text-xs text-muted">{data.timezone}</Ltr>
          </Field>
        </div>
      )}
      {can("recordings.settings") && (
        <div>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={recordings} onChange={(e) => setRecordings(e.target.checked)} />
            {t("system.backup.recordings")}
          </label>
          <p className="text-[0.8125rem] text-muted">
            {t("system.backup.recordingsSize", {
              size: formatGb(data.recordings_bytes, i18n.language),
              keep: data.keep.toLocaleString(i18n.language),
            })}
          </p>
        </div>
      )}
      <button type="submit" className={btn.primary} disabled={save.isPending || !time}>
        {save.isPending ? t("common.saving") : t("system.backup.save")}
      </button>
    </form>
  );
}

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { type Backups, BACKUPS_KEY, backupsApi, type BackupTarget, type HostKey } from "../api/backups";
import { ConfirmDelete } from "../components/ConfirmDelete";
import { btn, Dialog, inputClass } from "../components/Dialog";
import { ErrorAlert, Field, Ltr } from "../components/Form";
import { BACKUP_ERRORS } from "./backupErrors";

const ID = {
  kind: "target-kind",
  host: "target-host",
  port: "target-port",
  share: "target-share",
  folder: "target-folder",
  username: "target-username",
  password: "target-password",
} as const;
const KINDS = ["sftp", "smb"] as const;
const PORT = { sftp: "22", smb: "445" } as const;

/** Admin: another machine that gets a copy of every backup. */
export function BackupTargetForm({ data }: { data: Backups }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const saved = data.target;
  const [kind, setKind] = useState<BackupTarget["kind"]>(saved?.kind ?? "sftp");
  const [host, setHost] = useState(saved?.host ?? "");
  const [port, setPort] = useState(saved?.port ? String(saved.port) : "");
  const [share, setShare] = useState(saved?.share ?? "");
  const [folder, setFolder] = useState(saved?.folder ?? "");
  const [username, setUsername] = useState(saved?.username ?? "");
  const [password, setPassword] = useState("");
  const [asking, setAsking] = useState<HostKey | null>(null);
  const [removing, setRemoving] = useState(false);
  const number = port ? Number(port) : null;

  const save = useMutation({
    mutationFn: (hostKey: string) =>
      backupsApi.saveTarget({
        kind,
        host,
        port: number,
        share: kind === "smb" ? share : "",
        folder,
        username,
        ...(password ? { password } : {}),
        ...(hostKey ? { host_key: hostKey } : {}),
      }),
    onSuccess: (next) => queryClient.setQueryData(BACKUPS_KEY, next),
    onSettled: () => setAsking(null),
  });
  const look = useMutation({
    mutationFn: () => backupsApi.hostKey(host, number),
    onSuccess: (found) => {
      const known = saved?.host === host && saved.port === number && saved.fingerprint === found.fingerprint;
      if (known) save.mutate(found.host_key);
      else setAsking(found);
    },
  });
  const busy = save.isPending || look.isPending;
  const changed = asking && saved?.kind === "sftp" && saved.host === host && saved.port === number;

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    save.reset();
    look.reset();
    if (kind === "sftp") look.mutate();
    else save.mutate("");
  }

  const text = (id: string, value: string, set: (value: string) => void) => (
    <input
      id={id}
      dir="ltr"
      autoComplete="off"
      className={inputClass}
      value={value}
      onChange={(e) => set(e.target.value)}
    />
  );

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      data-testid="backup-target"
      className="space-y-3 border-t border-slate-200 pt-4 dark:border-slate-700"
    >
      <h3 className="font-semibold">{t("system.backup.target.title")}</h3>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.backup.target.help")}</p>
      {data.copy_good && (
        <p className="text-sm">
          {t("system.backup.target.lastGood", { when: new Date(data.copy_good).toLocaleString(i18n.language) })}
        </p>
      )}
      {look.isError && <ErrorAlert error={look.error} known={BACKUP_ERRORS} />}
      {save.isError && <ErrorAlert error={save.error} known={BACKUP_ERRORS} />}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field id={ID.kind} label={t("system.backup.target.kind")}>
          <select
            id={ID.kind}
            className={inputClass}
            value={kind}
            onChange={(e) => setKind(e.target.value as BackupTarget["kind"])}
          >
            {KINDS.map((value) => (
              <option key={value} value={value}>
                {t(`system.backup.target.${value}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field id={ID.host} label={t("system.backup.target.host")}>
          {text(ID.host, host, setHost)}
        </Field>
        <Field id={ID.port} label={t("system.backup.target.port", { port: PORT[kind] })}>
          <input
            id={ID.port}
            type="number"
            min={1}
            max={65535}
            dir="ltr"
            className={inputClass}
            value={port}
            onChange={(e) => setPort(e.target.value)}
          />
        </Field>
        {kind === "smb" && (
          <Field id={ID.share} label={t("system.backup.target.share")}>
            {text(ID.share, share, setShare)}
          </Field>
        )}
        <Field id={ID.folder} label={t("system.backup.target.folder")}>
          {text(ID.folder, folder, setFolder)}
        </Field>
        <Field id={ID.username} label={t("system.backup.target.username")}>
          {text(ID.username, username, setUsername)}
        </Field>
        <Field
          id={ID.password}
          label={t(saved ? "system.backup.target.passwordNew" : "system.backup.target.password")}
        >
          <input
            id={ID.password}
            type="password"
            dir="ltr"
            autoComplete="new-password"
            className={inputClass}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
      </div>
      {saved?.fingerprint && (
        <p className="text-sm">
          {t("system.backup.target.fingerprint")}{" "}
          <Ltr className="font-mono text-xs break-all">{saved.fingerprint}</Ltr>
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={btn.primary} disabled={busy || !host || !username}>
          {busy ? t("system.backup.target.testing") : t("system.backup.target.save")}
        </button>
        {saved && (
          <button type="button" className={btn.secondary} disabled={busy} onClick={() => setRemoving(true)}>
            {t("system.backup.target.remove")}
          </button>
        )}
      </div>
      {asking && (
        <Dialog
          title={t("system.backup.target.keyTitle")}
          onClose={() => setAsking(null)}
          footer={
            <>
              <button type="button" className={btn.secondary} onClick={() => setAsking(null)}>
                {t("common.cancel")}
              </button>
              <button
                type="button"
                className={changed ? btn.danger : btn.primary}
                disabled={busy}
                onClick={() => save.mutate(asking.host_key)}
              >
                {t("system.backup.target.keyAccept")}
              </button>
            </>
          }
        >
          <div className="space-y-3">
            {changed && (
              <p role="alert" className="font-semibold text-red-700 dark:text-red-400">
                {t("system.backup.target.keyChanged")}
              </p>
            )}
            <p>{t("system.backup.target.keyHelp", { host })}</p>
            <Ltr className="font-mono text-sm break-all">{asking.fingerprint}</Ltr>
          </div>
        </Dialog>
      )}
      {removing && (
        <ConfirmDelete
          title={t("system.backup.target.remove")}
          message={t("system.backup.target.removeConfirm")}
          remove={() => backupsApi.removeTarget()}
          onDone={() => void queryClient.invalidateQueries({ queryKey: BACKUPS_KEY })}
          onClose={() => setRemoving(false)}
          known={BACKUP_ERRORS}
        />
      )}
    </form>
  );
}

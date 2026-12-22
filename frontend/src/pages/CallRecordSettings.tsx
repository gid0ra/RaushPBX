import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { callRecordsApi, CDR_ERRORS } from "../api/callRecords";
import { btn, inputClass } from "../components/Dialog";
import { describedBy, ErrorAlert, Field } from "../components/Form";

export const RETENTION_MIN = 30;
export const RETENTION_MAX = 3650;

export function validRetention(value: string): boolean {
  const n = Number(value);
  return /^[0-9]+$/.test(value) && n >= RETENTION_MIN && n <= RETENTION_MAX;
}

/** Admin: how long call records are kept before the daily cleanup deletes them. */
export function CallRecordSettings() {
  const query = useQuery({ queryKey: ["settings", "call-records"], queryFn: callRecordsApi.settings });
  if (!query.data) return null;
  return <RetentionForm initial={String(query.data.retention_days)} />;
}

function RetentionForm({ initial }: { initial: string }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [days, setDays] = useState(initial);
  const [touched, setTouched] = useState(false);
  const [saved, setSaved] = useState(false);
  const error = touched && !validRetention(days) ? "system.calls.invalid" : undefined;
  const aria = describedBy("cdr-retention", error, true);
  const help = t("system.calls.help", { min: RETENTION_MIN, max: RETENTION_MAX });

  const save = useMutation({
    mutationFn: () => callRecordsApi.saveSettings(Number(days)),
    onSuccess: (data) => {
      queryClient.setQueryData(["settings", "call-records"], data);
      setSaved(true);
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    setSaved(false);
    if (validRetention(days)) save.mutate();
  }

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800"
    >
      <h2 className="text-lg font-semibold">{t("system.calls.title")}</h2>
      {save.isError && <ErrorAlert error={save.error} known={CDR_ERRORS} />}
      {saved && (
        <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">
          {t("system.calls.saved")}
        </p>
      )}
      <Field id="cdr-retention" label={t("system.calls.retention")} error={error} help={help}>
        <input
          id="cdr-retention"
          className={`${inputClass} max-w-32`}
          dir="ltr"
          inputMode="numeric"
          value={days}
          onChange={(e) => {
            setDays(e.target.value.trim());
            setSaved(false);
          }}
          {...aria}
        />
      </Field>
      <div className="flex justify-end">
        <button type="submit" disabled={save.isPending} className={btn.primary}>
          {save.isPending ? t("common.saving") : t("common.save")}
        </button>
      </div>
    </form>
  );
}

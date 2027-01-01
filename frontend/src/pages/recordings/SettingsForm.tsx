import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  KEEP_DAYS,
  MAX_GB,
  RECORDING_ERRORS,
  RECORDING_SETTINGS_KEY,
  recordingsApi,
  type RecordingState,
} from "../../api/recordings";
import { inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field, note } from "../../components/Form";
import { fields, FormGroup, FormPanel, Switch } from "../../components/FormPanel";
import type { Unsaved } from "../../components/Unsaved";

const within = (value: string, [min, max]: readonly [number, number]) =>
  /^[0-9]{1,6}$/.test(value) && Number(value) >= min && Number(value) <= max;

/** The main switch, how long and how much. Switching on needs a confirmation that it is lawful. */
export function SettingsForm({ now, unsaved, onClose }: { now: RecordingState; unsaved: Unsaved; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [all, setAll] = useState(now.all);
  const [lawful, setLawful] = useState(false);
  const [days, setDays] = useState(String(now.keep_days));
  const [gb, setGb] = useState(String(now.max_gb));
  const [touched, setTouched] = useState(false);
  const num = (n: number) => n.toLocaleString(i18n.language);

  const turnsOn = all && !now.all;
  const errors = {
    days: within(days, KEEP_DAYS) ? undefined : "errors.recording.invalid_keep_days",
    gb: within(gb, MAX_GB) ? undefined : "errors.recording.invalid_max_gb",
    law: turnsOn && !lawful ? "errors.recording.law_not_confirmed" : undefined,
  };
  const shown = touched ? errors : { days: undefined, gb: undefined, law: undefined };
  const aria = {
    law: describedBy("rec-law", shown.law),
    days: describedBy("rec-days", shown.days, true),
    gb: describedBy("rec-gb", shown.gb, true),
  };
  const save = useMutation({
    mutationFn: () =>
      recordingsApi.saveSettings({ all, keep_days: Number(days), max_gb: Number(gb), law_confirmed: turnsOn && lawful }),
    onSuccess: (data) => {
      queryClient.setQueryData(RECORDING_SETTINGS_KEY, data);
      onClose();
    },
  });

  return (
    <FormPanel
      title={t("recordings.settings")}
      values={{ all, days, gb, lawful }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={() => {
        setTouched(true);
        if (!errors.days && !errors.gb && !errors.law) save.mutate();
      }}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={RECORDING_ERRORS} />}
      <Switch
        id="rec-all"
        label={t("recordings.all")}
        help={t("recordings.allHelp")}
        checked={all}
        onChange={setAll}
      />
      {turnsOn && (
        <div className={note.ask}>
          <p>{t("recordings.law")}</p>
          <label className="mt-2 flex min-h-11 cursor-pointer items-center gap-3 font-medium">
            <input
              type="checkbox"
              className="size-5 shrink-0 accent-accent"
              checked={lawful}
              onChange={(e) => setLawful(e.target.checked)}
              {...aria.law}
            />
            {t("recordings.lawConfirm")}
          </label>
          {shown.law && (
            <span id="rec-law-error" className="mt-1 block text-[0.8125rem] text-bad">
              {t(shown.law)}
            </span>
          )}
        </div>
      )}
      <FormGroup title={t("recordings.storage")}>
        <div className={fields}>
          <Field id="rec-days" label={t("recordings.keepDays")} error={shown.days} help={t("recordings.keepDaysHelp")}>
            <input
              id="rec-days"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={days}
              onChange={(e) => setDays(e.target.value.trim())}
              {...aria.days}
            />
          </Field>
          <Field id="rec-gb" label={t("recordings.maxGb")} error={shown.gb} help={t("recordings.maxGbHelp")}>
            <input
              id="rec-gb"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={gb}
              onChange={(e) => setGb(e.target.value.trim())}
              {...aria.gb}
            />
          </Field>
        </div>
        {within(gb, MAX_GB) && (
          // Two people, each 24 kbit/s, and the mixed file: about 32 MB for an hour.
          <p className="text-[0.8125rem] text-muted">{t("recordings.enoughFor", { hours: num(Math.round(Number(gb) * 31)) })}</p>
        )}
      </FormGroup>
    </FormPanel>
  );
}

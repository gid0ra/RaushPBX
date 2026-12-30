import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { DAYS, type Day, type Holiday, IVR_ERRORS, type Schedule, schedulesApi, type TimeRange, validateSchedule } from "../../api/ivr";
import { callSettingsApi } from "../../api/trunks";
import { ME_KEY, useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { DateField } from "../../components/DateField";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Spinner } from "../../components/Spinner";

type Open = { kind: "create" } | { kind: "edit"; schedule: Schedule } | { kind: "delete"; schedule: Schedule } | null;

/** Iran: Saturday to Wednesday 08:00-16:00, Thursday 08:00-12:00. */
const DEFAULT_RANGES: TimeRange[] = [
  { days: ["sat", "sun", "mon", "tue", "wed"], start: "08:00", end: "16:00" },
  { days: ["thu"], start: "08:00", end: "12:00" },
];

/** A Gregorian date, and in Persian also the Persian (Solar Hijri) calendar date. */
export function useDateText() {
  const { i18n } = useTranslation();
  return (iso: string) => {
    const date = new Date(`${iso}T12:00:00Z`);
    if (Number.isNaN(date.getTime())) return iso;
    const opts: Intl.DateTimeFormatOptions = { year: "numeric", month: "long", day: "numeric", timeZone: "UTC" };
    if (i18n.language === "fa") {
      return new Intl.DateTimeFormat("fa-IR-u-ca-persian", { ...opts, weekday: "long" }).format(date);
    }
    return new Intl.DateTimeFormat(i18n.language, { ...opts, weekday: "short" }).format(date);
  };
}

export function SchedulesPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const canManage = can("hours.manage");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const schedules = useQuery({ queryKey: ["schedules", "list"], queryFn: schedulesApi.list, refetchInterval: 60_000 });
  const settings = useQuery({ queryKey: ["routes", "settings"], queryFn: callSettingsApi.get });
  const close = () => setOpen(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["schedules"] });

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="me-auto text-2xl font-bold">{t("hours.title")}</h1>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => setOpen({ kind: "create" })}>
            {t("hours.create")}
          </button>
        )}
      </div>
      <p className="text-sm text-ink2">{t("hours.intro")}</p>
      {settings.data && <TimezoneForm key={settings.data.timezone} initial={settings.data.timezone} readOnly={!can("system.manage")} />}
      {schedules.isError && <ErrorAlert error={schedules.error} known={IVR_ERRORS} />}
      {schedules.isPending ? (
        <Spinner />
      ) : schedules.data?.length === 0 ? (
        <EmptyNote>{t("hours.empty")}</EmptyNote>
      ) : (
        <div className={tableWrap}>
          <table className="stack w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("hours.field.name")}</th>
                <th className="p-3 text-start">{t("hours.field.ranges")}</th>
                <th className="p-3 text-start">{t("hours.field.holidays")}</th>
                <th className="p-3 text-start">{t("hours.field.now")}</th>
                {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
              </tr>
            </thead>
            <tbody>
              {schedules.data?.map((s) => (
                <tr key={s.id} className={rowClass} data-testid={`schedule-${s.id}`}>
                  <td data-label={t("hours.field.name")} className="p-3">{s.name}</td>
                  <td data-label={t("hours.field.ranges")} className="p-3">
                    <RangesText ranges={s.ranges} />
                  </td>
                  <td data-label={t("hours.field.holidays")} className="p-3">{t("hours.holidayCount", { count: s.holidays.length })}</td>
                  <td data-label={t("hours.field.now")} className="p-3">
                    <span
                      className={`rounded px-2 py-0.5 text-xs ${
                        s.open_now
                          ? "bg-good-soft text-on-good-soft"
                          : "bg-key"
                      }`}
                    >
                      {s.open_now ? t("hours.open") : t("hours.closed")}
                    </span>
                  </td>
                  {canManage && (
                    <td className="p-3">
                      <div className="flex justify-end gap-2">
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "edit", schedule: s })}>
                          {t("common.edit")}
                        </button>
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "delete", schedule: s })}>
                          {t("common.delete")}
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {open?.kind === "create" && <ScheduleDialog onClose={close} />}
      {open?.kind === "edit" && <ScheduleDialog schedule={open.schedule} onClose={close} />}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("hours.deleteTitle", { name: open.schedule.name })}
          message={t("hours.deleteConfirm", { name: open.schedule.name })}
          remove={() => schedulesApi.remove(open.schedule.id)}
          onDone={refresh}
          onClose={close}
          known={IVR_ERRORS}
        />
      )}
    </section>
  );
}

export function RangesText({ ranges }: { ranges: TimeRange[] }) {
  const { t } = useTranslation();
  if (ranges.length === 0) return <>{t("hours.alwaysClosed")}</>;
  return (
    <ul className="space-y-0.5">
      {ranges.map((r, i) => (
        <li key={i}>
          {`${DAYS.filter((d) => r.days.includes(d)).map((d) => t(`hours.day.${d}`)).join(t("hours.daySeparator"))} `}
          <span dir="ltr">{`${r.start}–${r.end}`}</span>
        </li>
      ))}
    </ul>
  );
}

function TimezoneForm({ initial, readOnly }: { initial: string; readOnly: boolean }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [tz, setTz] = useState(initial);
  const save = useMutation({
    mutationFn: () => callSettingsApi.update({ timezone: tz.trim() }),
    onSuccess: (data) => {
      queryClient.setQueryData(["routes", "settings"], data);
      void queryClient.invalidateQueries({ queryKey: ["schedules"] });
      void queryClient.invalidateQueries({ queryKey: ME_KEY }); // the time zone of the panel
    },
  });
  const tzAria = describedBy("hours-timezone", undefined, true);
  function onSubmit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }
  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-wrap items-end gap-3">
      <div className="min-w-60">
        <Field id="hours-timezone" label={t("hours.timezone")} help={t("hours.timezoneHelp")}>
          <input
            id="hours-timezone"
            className={inputClass}
            dir="ltr"
            value={tz}
            disabled={readOnly}
            onChange={(e) => setTz(e.target.value)}
            {...tzAria}
          />
        </Field>
      </div>
      {!readOnly && tz.trim() !== initial && (
        <button type="submit" disabled={save.isPending} className={btn.secondary}>
          {save.isPending ? t("common.saving") : t("common.save")}
        </button>
      )}
      {save.isError && <ErrorAlert error={save.error} known={IVR_ERRORS} />}
    </form>
  );
}

function ScheduleDialog({ schedule, onClose }: { schedule?: Schedule; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const dateText = useDateText();
  const [name, setName] = useState(schedule?.name ?? "");
  const [ranges, setRanges] = useState<TimeRange[]>(schedule?.ranges ?? DEFAULT_RANGES);
  const [holidays, setHolidays] = useState<Holiday[]>(schedule?.holidays ?? []);
  const [touched, setTouched] = useState(false);
  const errors = validateSchedule({ name, ranges, holidays });
  const shown = touched ? errors : {};

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: name.trim(),
        ranges,
        holidays: holidays.map((h) => ({ date: h.date, label: h.label.trim() })),
      };
      if (schedule) await schedulesApi.update(schedule.id, body);
      else await schedulesApi.create(body);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["schedules"] });
      onClose();
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  const nameAria = describedBy("hours-name", shown.name);
  const setRange = (i: number, r: TimeRange) => setRanges(ranges.map((x, j) => (j === i ? r : x)));
  const toggleDay = (i: number, d: Day) => {
    const r = ranges[i];
    setRange(i, { ...r, days: r.days.includes(d) ? r.days.filter((x) => x !== d) : [...r.days, d] });
  };
  const setHoliday = (i: number, h: Holiday) => setHolidays(holidays.map((x, j) => (j === i ? h : x)));

  return (
    <Dialog title={schedule ? t("hours.editTitle", { name: schedule.name }) : t("hours.createTitle")} onClose={onClose} wide>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && <ErrorAlert error={save.error} known={IVR_ERRORS} />}
        <Field id="hours-name" label={t("hours.field.name")} error={shown.name}>
          <input
            id="hours-name"
            className={inputClass}
            value={name}
            onChange={(e) => setName(e.target.value)}
            {...nameAria}
          />
        </Field>

        <fieldset className="space-y-3 rounded-md border border-line p-3">
          <legend className="px-1 text-sm font-medium">{t("hours.field.ranges")}</legend>
          {ranges.length === 0 && <p className="text-sm text-muted">{t("hours.form.noRanges")}</p>}
          {ranges.map((r, i) => (
            <div key={i} className="space-y-2 border-b border-line pb-3 last:border-0" data-testid={`range-${i}`}>
              <div className="flex flex-wrap gap-3" role="group" aria-label={t("hours.form.daysOf", { n: i + 1 })}>
                {DAYS.map((d) => (
                  <label key={d} className="flex items-center gap-1 text-sm">
                    <input type="checkbox" checked={r.days.includes(d)} onChange={() => toggleDay(i, d)} />
                    <span>{t(`hours.day.${d}`)}</span>
                  </label>
                ))}
              </div>
              <div className="flex flex-wrap items-end gap-2">
                <div>
                  <label htmlFor={`range-start-${i}`} className="text-sm font-medium">
                    {t("hours.field.start")}
                  </label>
                  <input
                    id={`range-start-${i}`}
                    className={`${inputClass} w-24`}
                    dir="ltr"
                    inputMode="numeric"
                    value={r.start}
                    onChange={(e) => setRange(i, { ...r, start: e.target.value.trim() })}
                  />
                </div>
                <div>
                  <label htmlFor={`range-end-${i}`} className="text-sm font-medium">
                    {t("hours.field.end")}
                  </label>
                  <input
                    id={`range-end-${i}`}
                    className={`${inputClass} w-24`}
                    dir="ltr"
                    inputMode="numeric"
                    value={r.end}
                    onChange={(e) => setRange(i, { ...r, end: e.target.value.trim() })}
                  />
                </div>
                <button
                  type="button"
                  className={btn.small}
                  aria-label={t("hours.form.removeRange", { n: i + 1 })}
                  onClick={() => setRanges(ranges.filter((_, j) => j !== i))}
                >
                  {t("common.remove")}
                </button>
              </div>
              {shown[`range-${i}`] && (
                <span className="text-sm text-bad">{t(shown[`range-${i}`])}</span>
              )}
            </div>
          ))}
          <p className="text-sm text-muted">{t("hours.form.timeHelp")}</p>
          <button
            type="button"
            className={btn.small}
            onClick={() => setRanges([...ranges, { days: [], start: "08:00", end: "16:00" }])}
          >
            {t("hours.form.addRange")}
          </button>
        </fieldset>

        <fieldset className="space-y-3 rounded-md border border-line p-3">
          <legend className="px-1 text-sm font-medium">{t("hours.field.holidays")}</legend>
          {holidays.length === 0 && <p className="text-sm text-muted">{t("hours.form.noHolidays")}</p>}
          {holidays.map((h, i) => (
            <div key={i} className="space-y-1" data-testid={`holiday-${i}`}>
              <div className="flex flex-wrap items-end gap-2">
                <div className="w-44">
                  <label htmlFor={`holiday-date-${i}`} className="text-sm font-medium">
                    {t("hours.field.date")}
                  </label>
                  <DateField
                    id={`holiday-date-${i}`}
                    value={h.date}
                    onChange={(date) => setHoliday(i, { ...h, date })}
                  />
                </div>
                <div className="min-w-40 flex-1">
                  <label htmlFor={`holiday-label-${i}`} className="text-sm font-medium">
                    {t("hours.field.holidayLabel")}
                  </label>
                  <input
                    id={`holiday-label-${i}`}
                    className={inputClass}
                    value={h.label}
                    onChange={(e) => setHoliday(i, { ...h, label: e.target.value })}
                  />
                </div>
                <button
                  type="button"
                  className={btn.small}
                  aria-label={t("hours.form.removeHoliday", { n: i + 1 })}
                  onClick={() => setHolidays(holidays.filter((_, j) => j !== i))}
                >
                  {t("common.remove")}
                </button>
              </div>
              {h.date && <p className="text-sm text-muted">{dateText(h.date)}</p>}
              {shown[`holiday-${i}`] && (
                <span className="text-sm text-bad">{t(shown[`holiday-${i}`])}</span>
              )}
            </div>
          ))}
          <button type="button" className={btn.small} onClick={() => setHolidays([...holidays, { date: "", label: "" }])}>
            {t("hours.form.addHoliday")}
          </button>
        </fieldset>

        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={save.isPending} className={btn.primary}>
            {save.isPending ? t("common.saving") : t("common.save")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

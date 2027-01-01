import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import {
  type Call,
  type CallFilters,
  callRecordsApi,
  CDR_ERRORS,
  EXTENSION_FILTER,
  filtersAddress,
  filtersFrom,
  formatSeconds,
  NUMBER_FILTER,
} from "../../api/callRecords";
import { RECORDING_ERRORS, RECORDING_SETTINGS_KEY, recordingsApi, type RecordingState } from "../../api/recordings";
import { useAuth } from "../../auth";
import { DateField } from "../../components/DateField";
import { useGroupsAndQueues } from "../../components/DestinationPicker";
import { btn, inputClass } from "../../components/Dialog";
import { card, describedBy, EmptyNote, ErrorAlert, Field, Ltr, note, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Beside } from "../../components/FormPanel";
import { PageHead } from "../../components/PageHead";
import { Spinner } from "../../components/Spinner";
import { useUnsaved } from "../../components/Unsaved";
import { formatGb, formatTime, pbxToday } from "../../format";
import { PlayCell, Player } from "./Player";
import { SettingsForm } from "./SettingsForm";

const PAGE_SIZE = 50;
const WHEN = { dateStyle: "short", timeStyle: "short" } as const;
const REFRESH_MS = 30_000;
/** What the page shows first: today and the six days before. */
const DAYS_BEFORE = 6;

function startFilters(params: URLSearchParams): CallFilters {
  const found = filtersFrom(params);
  if (!params.get("from"))
    found.dayFrom = new Date(Date.parse(pbxToday()) - DAYS_BEFORE * 86_400_000).toISOString().slice(0, 10);
  return { ...found, direction: "", result: "", only: {}, recorded: true };
}

/** Calls with a recording. Only for users who may listen. */
export function RecordingsPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canManage = can("recordings.settings");
  const [params, setParams] = useSearchParams();
  const [filters, setFilters] = useState<CallFilters>(() => startFilters(params));
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Call | null>(null);
  const [editing, setEditing] = useState(false);
  const unsaved = useUnsaved();
  const { queues } = useGroupsAndQueues();
  const set = (change: Partial<CallFilters>) => {
    setFilters((f) => ({ ...f, ...change }));
    setPage(1);
  };

  const errors = {
    extension: filters.extension && !EXTENSION_FILTER.test(filters.extension) ? "calls.filter.extensionInvalid" : undefined,
    number: filters.number && !NUMBER_FILTER.test(filters.number) ? "calls.filter.numberInvalid" : undefined,
    range: filters.dayFrom > filters.dayTo ? "calls.filter.rangeInvalid" : undefined,
  };
  const aria = {
    to: describedBy("rec-to", errors.range),
    number: describedBy("rec-number", errors.number),
    extension: describedBy("rec-extension", errors.extension),
  };
  const valid = !errors.extension && !errors.number && !errors.range;
  const address = filtersAddress(filters).toString();
  useEffect(() => {
    if (valid) setParams(address, { replace: true });
    // Only when a filter changed: setParams is a new function after every change of the address.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [address, valid]);

  const settings = useQuery({ queryKey: RECORDING_SETTINGS_KEY, queryFn: recordingsApi.settings, enabled: canManage });
  const list = useQuery({
    queryKey: ["cdr", "recorded", filters, page],
    queryFn: ({ signal }) => callRecordsApi.list(filters, page, PAGE_SIZE, signal),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
    enabled: valid,
  });
  const pages = Math.max(1, Math.ceil((list.data?.total ?? 0) / PAGE_SIZE));

  return (
    <section className="space-y-4">
      <PageHead title={t("recordings.title")}>
        {settings.data && (
          <button type="button" className={btn.secondary} onClick={() => unsaved.leave(() => setEditing(true))}>
            {t("recordings.settings")}
          </button>
        )}
      </PageHead>
      {settings.isError && <ErrorAlert error={settings.error} known={RECORDING_ERRORS} />}
      {settings.data && <State now={settings.data} />}
      <Beside
        panel={
          editing &&
          settings.data && <SettingsForm now={settings.data} unsaved={unsaved} onClose={() => setEditing(false)} />
        }
      >
        <form
          role="search"
          aria-label={t("recordings.filter")}
          onSubmit={(e) => e.preventDefault()}
          className={`${card} grid gap-3 p-5 sm:grid-cols-3 lg:grid-cols-5`}
        >
          <Field id="rec-from" label={t("calls.filter.from")}>
            <DateField id="rec-from" value={filters.dayFrom} onChange={(dayFrom) => set({ dayFrom })} />
          </Field>
          <Field id="rec-to" label={t("calls.filter.to")} error={errors.range}>
            <DateField id="rec-to" value={filters.dayTo} onChange={(dayTo) => set({ dayTo })} {...aria.to} />
          </Field>
          <Field id="rec-number" label={t("calls.filter.number")} error={errors.number}>
            <input
              id="rec-number"
              className={inputClass}
              dir="ltr"
              inputMode="tel"
              value={filters.number}
              onChange={(e) => set({ number: e.target.value.trim() })}
              {...aria.number}
            />
          </Field>
          <Field id="rec-extension" label={t("calls.filter.extension")} error={errors.extension}>
            <input
              id="rec-extension"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={filters.extension}
              onChange={(e) => set({ extension: e.target.value.trim() })}
              {...aria.extension}
            />
          </Field>
          <Field id="rec-queue" label={t("recordings.queue")}>
            <select id="rec-queue" className={inputClass} value={filters.menu} onChange={(e) => set({ menu: e.target.value })}>
              <option value="">{t("calls.filter.all")}</option>
              {queues.map((q) => (
                <option key={q.number} value={q.number}>
                  {`${q.number} · ${q.name}`}
                </option>
              ))}
            </select>
          </Field>
        </form>

        {list.isError && <ErrorAlert error={list.error} known={CDR_ERRORS} />}
        {list.isPending && valid ? (
          <Spinner />
        ) : list.data?.items.length === 0 ? (
          <EmptyNote>{t("recordings.empty")}</EmptyNote>
        ) : (
          <div className={tableWrap}>
            <table className="w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("recordings.play")}</th>
                  <th className="p-3 text-start">{t("calls.col.from")}</th>
                  <th className="p-3 text-start">{t("calls.col.to")}</th>
                  <th className="extra p-3 text-start">{t("calls.col.extension")}</th>
                  <th className="extra p-3 text-start">{t("calls.col.direction")}</th>
                  <th className="p-3 text-start">{t("calls.col.time")}</th>
                  <th className="p-3 text-start">{t("recordings.length")}</th>
                </tr>
              </thead>
              <tbody>
                {list.data?.items.map((call) => (
                  <tr
                    key={call.id}
                    data-testid={`recorded-${call.id}`}
                    className={`${rowClass} ${open?.id === call.id ? "bg-sel text-on-sel" : ""}`}
                  >
                    <td className="p-3">
                      <PlayCell call={call} onPlay={() => setOpen(call)} />
                    </td>
                    <td className="p-3 font-semibold">
                      <Ltr>{call.from_number || "–"}</Ltr>
                    </td>
                    <td className="p-3 font-semibold">
                      <Ltr>{call.to_number || "–"}</Ltr>
                    </td>
                    <td className="extra p-3">
                      <Ltr>{call.extension || "–"}</Ltr>
                    </td>
                    <td className="extra p-3">{t(`calls.direction.${call.direction}`)}</td>
                    <td className="p-3 whitespace-nowrap">
                      {call.start && formatTime(call.start, i18n.language, WHEN)}
                    </td>
                    <td className="p-3">
                      <Ltr>{formatSeconds((call.recording?.duration_ms ?? 0) / 1000)}</Ltr>
                      {call.recording?.state === "incomplete" && (
                        <span className="block text-xs text-muted">{t("recordings.incomplete")}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {pages > 1 && (
          <nav aria-label={t("recordings.paging")} className="flex items-center justify-center gap-3">
            <button type="button" className={btn.small} disabled={page <= 1} onClick={() => setPage(page - 1)}>
              {t("common.previous")}
            </button>
            <span>{t("extensions.pageOf", { page, pages })}</span>
            <button type="button" className={btn.small} disabled={page >= pages} onClick={() => setPage(page + 1)}>
              {t("common.next")}
            </button>
          </nav>
        )}
        {open?.recording && (
          <Player key={open.recording.id} call={open} recording={open.recording} onClose={() => setOpen(null)} />
        )}
      </Beside>
      {unsaved.question}
    </section>
  );
}

/** Is it on, and is there room? */
function State({ now }: { now: RecordingState }) {
  const { t, i18n } = useTranslation();
  const tone = now.level === "ok" ? (now.all ? note.good : note.info) : now.level === "near" ? note.warn : note.bad;
  return (
    <div className={`${tone} flex flex-wrap justify-between gap-x-6 gap-y-1`} data-testid="recording-state">
      <p>
        {t(now.all ? "recordings.isOn" : "recordings.isOff")}
        {now.level !== "ok" && ` ${t(`recordings.level.${now.level}`)}`}
      </p>
      <p>
        {t("recordings.used", {
          used: formatGb(now.used_bytes, i18n.language),
          max: now.max_gb.toLocaleString(i18n.language),
          days: now.keep_days.toLocaleString(i18n.language),
        })}
      </p>
    </div>
  );
}

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import {
  type Call,
  CALL_RESULTS,
  type CallFilters,
  type CallResult as Result,
  callRecordsApi,
  CDR_ERRORS,
  DIRECTIONS,
  type Direction,
  filtersAddress,
  filtersFrom,
  EXTENSION_FILTER,
  formatSeconds,
  NUMBER_FILTER,
} from "../../api/callRecords";
import { useNameList } from "../../api/names";
import { useAuth } from "../../auth";
import { Calculating, DownloadButton } from "../../components/Calculating";
import { CallResult } from "../../components/CallResult";
import { DateField } from "../../components/DateField";
import { btn, inputClass } from "../../components/Dialog";
import {
  card,
  describedBy,
  EmptyNote,
  ErrorAlert,
  Field,
  Ltr,
  note,
  rowClass,
  tableWrap,
  theadClass,
} from "../../components/Form";
import { useGroupsAndQueues } from "../../components/DestinationPicker";
import { Spinner } from "../../components/Spinner";
import { formatTime, pbxToday, pbxZone } from "../../format";
import { PageHead } from "../../components/PageHead";
import { PlayCell, Player } from "../recordings/Player";

export const PAGE_SIZE = 50;
/** New calls show up within this time (acceptance: "within seconds"). */
export const REFRESH_MS = 5_000;
/** A longer period is not asked again and again: with many calls that keeps the server busy. */
const REFRESH_DAYS = 31;
const NONE = "–";

function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

function filterErrors(f: CallFilters) {
  return {
    extensionError: f.extension && !EXTENSION_FILTER.test(f.extension) ? "calls.filter.extensionInvalid" : undefined,
    numberError: f.number && !NUMBER_FILTER.test(f.number) ? "calls.filter.numberInvalid" : undefined,
    rangeError: f.dayFrom && f.dayTo && f.dayFrom > f.dayTo ? "calls.filter.rangeInvalid" : undefined,
  };
}

function isValid(f: CallFilters): boolean {
  const e = filterErrors(f);
  return !e.extensionError && !e.numberError && !e.rangeError;
}

function refreshes(f: CallFilters): boolean {
  if (!f.dayFrom) return false;
  const last = f.dayTo || pbxToday();
  return Date.parse(last) - Date.parse(f.dayFrom) < REFRESH_DAYS * 86_400_000;
}

/** Call records: filters, table and CSV download. Read-only for every role. */
export function CallRecordsPage() {
  const { t, i18n } = useTranslation();
  const [params, setParams] = useSearchParams();
  const { can } = useAuth();
  const canListen = can("recordings.listen");
  const [playing, setPlaying] = useState<Call | null>(null);
  const [form, setForm] = useState<CallFilters>(() => {
    const found = filtersFrom(params);
    return { ...found, recorded: found.recorded && canListen };
  });
  const { extensionError, numberError, rangeError } = filterErrors(form);
  // Typing in a field waits a moment; with an invalid filter the last list stays.
  const filters = useDebounced(form, 300);
  const enabled = isValid(filters);
  const address = filtersAddress(filters).toString();
  useEffect(() => {
    if (enabled) setParams(address, { replace: true });
    // Only when a filter changed: setParams is a new function after every change of the address.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [address, enabled]);

  const key = JSON.stringify(filters);
  const [paging, setPaging] = useState({ key, page: 1 });
  const page = paging.key === key ? paging.page : 1;
  const setPage = (p: number) => setPaging({ key, page: p });

  const fresh = refreshes(filters);
  const list = useQuery({
    queryKey: ["cdr", "list", filters, page],
    queryFn: ({ signal }) => callRecordsApi.list(filters, page, PAGE_SIZE, signal),
    placeholderData: keepPreviousData,
    refetchInterval: fresh && REFRESH_MS,
    refetchOnWindowFocus: fresh,
    enabled,
  });
  const summary = useQuery({
    queryKey: ["cdr", "summary", filters],
    queryFn: ({ signal }) => callRecordsApi.summary(filters, signal),
    placeholderData: keepPreviousData,
    refetchInterval: fresh && REFRESH_MS,
    refetchOnWindowFocus: fresh,
    enabled,
  });
  const trunks = useNameList("trunks");
  const menus = useNameList("menus");
  const { groups, queues } = useGroupsAndQueues();
  // Menus, ring groups and queues all appear in the path of a call.
  const pathSteps = useMemo(
    () => [...(menus.data ?? []), ...groups, ...queues].sort((x, y) => x.number.localeCompare(y.number)),
    [menus.data, groups, queues],
  );
  const menuNames = useMemo(() => new Map(pathSteps.map((m) => [m.number, m.name])), [pathSteps]);
  const trunkLabels = useMemo(
    () => new Map((trunks.data ?? []).map((tr) => [tr.name, tr.label])),
    [trunks.data],
  );

  const total = list.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const num = (n: number) => n.toLocaleString(i18n.language);
  const set = <K extends keyof CallFilters>(k: K, v: CallFilters[K]) => setForm((f) => ({ ...f, [k]: v }));
  const exportUrl = callRecordsApi.exportUrl(filters);
  const extensionAria = describedBy("cdr-extension", extensionError);
  const numberAria = describedBy("cdr-number", numberError);
  const toAria = describedBy("cdr-to", rangeError);
  const s = summary.data;

  return (
    <section className="space-y-4">
      <PageHead title={t("calls.title")}>
        {enabled && (
          <DownloadButton url={exportUrl} name="call-records.csv" label={t("calls.export")} />
        )}
        {enabled && (
          <DownloadButton
            url={callRecordsApi.excelUrl(filters, i18n.language)}
            name="call-records.xlsx"
            label={t("calls.exportExcel")}
          />
        )}
      </PageHead>

      <form
        role="search"
        aria-label={t("calls.filter.title")}
        onSubmit={(e) => e.preventDefault()}
        className={`${card} grid gap-3 p-5 sm:grid-cols-3 lg:grid-cols-7`}
      >
        <Field id="cdr-from" label={t("calls.filter.from")}>
          <DateField id="cdr-from" value={form.dayFrom} onChange={(day) => set("dayFrom", day)} />
        </Field>
        <Field id="cdr-to" label={t("calls.filter.to")} error={rangeError}>
          <DateField id="cdr-to" value={form.dayTo} onChange={(day) => set("dayTo", day)} {...toAria} />
        </Field>
        <Field id="cdr-extension" label={t("calls.filter.extension")} error={extensionError}>
          <input
            id="cdr-extension"
            className={inputClass}
            dir="ltr"
            inputMode="numeric"
            value={form.extension}
            onChange={(e) => set("extension", e.target.value.trim())}
            {...extensionAria}
          />
        </Field>
        <Field id="cdr-number" label={t("calls.filter.number")} error={numberError}>
          <input
            id="cdr-number"
            className={inputClass}
            dir="ltr"
            inputMode="tel"
            value={form.number}
            onChange={(e) => set("number", e.target.value.trim())}
            {...numberAria}
          />
        </Field>
        <Field id="cdr-direction" label={t("calls.filter.direction")}>
          <select
            id="cdr-direction"
            className={inputClass}
            value={form.direction}
            onChange={(e) => set("direction", e.target.value as Direction | "")}
          >
            <option value="">{t("calls.filter.all")}</option>
            {DIRECTIONS.map((d) => (
              <option key={d} value={d}>
                {t(`calls.direction.${d}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="cdr-result" label={t("calls.filter.result")}>
          <select
            id="cdr-result"
            className={inputClass}
            value={form.result}
            onChange={(e) => set("result", e.target.value as Result | "")}
          >
            <option value="">{t("calls.filter.all")}</option>
            {CALL_RESULTS.map((r) => (
              <option key={r} value={r}>
                {t(`calls.result.${r}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="cdr-menu" label={t("calls.filter.menu")}>
          <select id="cdr-menu" className={inputClass} value={form.menu} onChange={(e) => set("menu", e.target.value)}>
            <option value="">{t("calls.filter.all")}</option>
            {pathSteps.map((m) => (
              <option key={m.number} value={m.number}>
                {`${m.number} · ${m.name}`}
              </option>
            ))}
          </select>
        </Field>
        {canListen && (
          <label className="flex min-h-11 cursor-pointer items-center gap-3 sm:col-span-full">
            <input
              type="checkbox"
              className="size-5 shrink-0 accent-accent"
              checked={form.recorded}
              onChange={(e) => set("recorded", e.target.checked)}
            />
            {t("recordings.only")}
          </label>
        )}
        <p className="text-[0.8125rem] text-muted sm:col-span-full">
          {t("calls.timezone")} <bdi dir="ltr">{pbxZone()}</bdi>
        </p>
      </form>

      <OnlyNote filters={form} onRemove={() => set("only", {})} />

      {s && (
        <p className="text-sm text-ink2" data-testid="cdr-summary">
          {t("calls.summary", {
            total: num(s.total),
            answered: num(s.answered),
            inbound: num(s.inbound),
            outbound: num(s.outbound),
            internal: num(s.internal),
          })}
          {s.service > 0 && ` · ${t("calls.summaryService", { n: num(s.service) })}`}
          {s.unknown > 0 && ` · ${t("calls.summaryUnknown", { n: num(s.unknown) })}`}
        </p>
      )}

      <Calculating busy={list.isPending || list.isPlaceholderData} />
      {list.isError && <ErrorAlert error={list.error} known={CDR_ERRORS} />}
      {list.isPending ? (
        <Spinner />
      ) : list.data && list.data.items.length === 0 ? (
        <EmptyNote>{t("calls.empty")}</EmptyNote>
      ) : (
        <div className={tableWrap}>
          <table className="w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("calls.col.time")}</th>
                <th className="p-3 text-start">{t("calls.col.direction")}</th>
                <th className="p-3 text-start">{t("calls.col.from")}</th>
                <th className="p-3 text-start">{t("calls.col.to")}</th>
                <th className="p-3 text-start">{t("calls.col.menus")}</th>
                <th className="p-3 text-start">{t("calls.col.extension")}</th>
                <th className="p-3 text-start">{t("calls.col.trunk")}</th>
                <th className="p-3 text-start">{t("calls.col.result")}</th>
                <th className="p-3 text-start">{t("calls.col.talk")}</th>
                {canListen && <th className="p-3 text-start">{t("recordings.one")}</th>}
              </tr>
            </thead>
            <tbody>
              {list.data?.items.map((call) => (
                <CallRow
                  key={call.id}
                  call={call}
                  trunkLabel={trunkLabels.get(call.trunk)}
                  menuNames={menuNames}
                  onPlay={canListen ? () => setPlaying(call) : undefined}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > PAGE_SIZE && (
        <nav aria-label={t("calls.paging")} className="flex items-center justify-center gap-3">
          <button type="button" className={btn.small} disabled={page <= 1} onClick={() => setPage(page - 1)}>
            {t("common.previous")}
          </button>
          <span>{t("extensions.pageOf", { page, pages })}</span>
          <button type="button" className={btn.small} disabled={page >= pages} onClick={() => setPage(page + 1)}>
            {t("common.next")}
          </button>
        </nav>
      )}
      {playing?.recording && (
        <Player key={playing.recording.id} call={playing} recording={playing.recording} onClose={() => setPlaying(null)} />
      )}
      <p className="text-xs text-muted">{t(fresh ? "calls.refreshNote" : "calls.noRefresh")}</p>
    </section>
  );
}

/** In words: the filters that came with a number of a report. */
function OnlyNote({ filters, onRemove }: { filters: CallFilters; onRemove: () => void }) {
  const { t, i18n } = useTranslation();
  const o = filters.only;
  const num = (v: string | undefined) => Number(v).toLocaleString(i18n.language);
  const queue = !o.queue || o.queue === "any" ? "" : o.queue;
  const parts = [
    o.role && t(`calls.only.role.${o.role}`, { extension: filters.extension }),
    o.via && (o.via === "direct" ? t("calls.only.direct") : t("calls.only.via", { number: o.via })),
    o.lost && t(`calls.only.lost.${o.lost}`),
    o.queue && (queue ? t("calls.only.queue", { number: queue }) : t("calls.only.anyQueue")),
    o.queue_result && t(`calls.only.result.${o.queue_result}`),
    o.survey && t(`calls.only.survey.${o.survey}`),
    o.score_id && t("calls.only.scoreId"),
    o.member &&
      t(o.member_result === "not-picked-up" ? "calls.only.memberRang" : "calls.only.member", { number: o.member }),
    o.wait_from && Number(o.wait_from) > 0 && t("calls.only.waitFrom", { s: num(o.wait_from) }),
    o.wait_to && t("calls.only.waitTo", { s: num(o.wait_to) }),
    o.talk_from && Number(o.talk_from) > 0 && t("calls.only.talkFrom", { s: num(o.talk_from) }),
    o.talk_to && t("calls.only.talkTo", { s: num(o.talk_to) }),
    o.weekday &&
      // 1 January 2024 was a Monday.
      new Date(Date.UTC(2024, 0, Number(o.weekday))).toLocaleDateString(i18n.language, {
        weekday: "long",
        timeZone: "UTC",
      }),
    o.hour && t("calls.only.hour", { hour: num(o.hour), next: num(String(Number(o.hour) + 1)) }),
    o.counted && t("calls.only.counted"),
  ].filter(Boolean);
  if (!parts.length) return null;
  return (
    <div className={`${note.info} flex flex-wrap items-center gap-3`} data-testid="calls-only">
      <p className="me-auto">{t("calls.only", { what: parts.join(t("calls.only.separator")) })}</p>
      <button type="button" className={btn.small} onClick={onRemove}>
        {t("calls.only.remove")}
      </button>
    </div>
  );
}

/** "Main menu (1) → 1001": the menus with the keys pressed, then the extension reached. */
export function MenuPath({ call, menuNames }: { call: Call; menuNames: Map<string, string> }) {
  const { t } = useTranslation();
  if (!call.menus.length) return <>{NONE}</>;
  const steps = call.menus.map((step) => {
    const name = menuNames.get(step.number) ?? step.number;
    const keys = step.keys.map((k) => (k === "-" ? t("calls.noKey") : k)).join(t("calls.keySeparator"));
    return keys ? t("calls.menuStep", { name, keys }) : name;
  });
  if (call.extension) steps.push(call.extension);
  return <>{steps.join(t("calls.pathSeparator"))}</>;
}

function CallRow({
  call,
  trunkLabel,
  menuNames,
  onPlay,
}: {
  call: Call;
  trunkLabel: string | undefined;
  menuNames: Map<string, string>;
  /** Only for users who may listen. */
  onPlay?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const when = call.start
    ? formatTime(call.start, i18n.language, { dateStyle: "short", timeStyle: "medium" })
    : NONE;
  const trunk = call.trunk ? (trunkLabel ?? call.trunk) : NONE;
  const talk = call.result === "answered" ? formatSeconds(call.talk) : NONE;
  // More than one record: several trunks tried, or several phones rung (groups, voicemail).
  const attempts =
    call.records > 1
      ? t(call.direction === "outbound" ? "calls.trunkAttempts" : "calls.attempts", { count: call.records })
      : null;
  return (
    <tr className={rowClass} data-testid={`call-${call.id}`}>
      <td className="p-3 whitespace-nowrap">{when}</td>
      <td className="p-3">{t(`calls.direction.${call.direction}`)}</td>
      <td className="p-3">
        <Ltr>{call.from_number || NONE}</Ltr>
      </td>
      <td className="p-3">
        <Ltr>{call.to_number || NONE}</Ltr>
      </td>
      <td className="p-3" data-testid={`call-${call.id}-menus`}>
        <MenuPath call={call} menuNames={menuNames} />
      </td>
      <td className="p-3">
        <Ltr>{call.extension || NONE}</Ltr>
      </td>
      <td className="p-3">{trunk}</td>
      <td className="p-3">
        <CallResult result={call.result} />
        {attempts && <span className="block text-xs text-muted">{attempts}</span>}
        {call.redirects?.map((r, i) => (
          <span key={i} className="block text-xs text-ink2">
            {t(
              r.to === "voicemail" || r.to === "announcement" ? `calls.redirected.${r.to}` : "calls.redirected.extension",
              r,
            )}
          </span>
        ))}
        {call.scores?.map((s, _, all) => (
          <span key={s.queue} className="block text-xs text-ink2">
            {t(all.length > 1 ? "calls.scoreQueue" : "calls.score", s)}
          </span>
        ))}
      </td>
      <td className="p-3">
        <Ltr>{talk}</Ltr>
      </td>
      {onPlay && (
        <td className="p-3">
          <PlayCell call={call} onPlay={onPlay} />
        </td>
      )}
    </tr>
  );
}

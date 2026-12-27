import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type Call,
  CALL_RESULTS,
  type CallFilters,
  type CallResult,
  callRecordsApi,
  CDR_ERRORS,
  DIRECTIONS,
  type Direction,
  emptyFilters,
  EXTENSION_FILTER,
  formatSeconds,
  NUMBER_FILTER,
} from "../../api/callRecords";
import { menusApi } from "../../api/ivr";
import { trunksApi } from "../../api/trunks";
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, Ltr, rowClass, tableWrap, theadClass } from "../../components/Form";
import { useGroupsAndQueues } from "../../components/DestinationPicker";
import { Spinner } from "../../components/Spinner";

export const PAGE_SIZE = 50;
/** New calls show up within this time (acceptance: "within seconds"). */
export const REFRESH_MS = 5_000;
const NONE = "–";

const RESULT_CLASS: Record<CallResult, string> = {
  answered: "text-emerald-700 dark:text-emerald-400",
  "no-answer": "text-amber-700 dark:text-amber-400",
  busy: "text-amber-700 dark:text-amber-400",
  failed: "text-red-700 dark:text-red-400",
  voicemail: "text-sky-700 dark:text-sky-400",
  denied: "text-red-700 dark:text-red-400",
  limit: "text-red-700 dark:text-red-400",
  "no-route": "text-red-700 dark:text-red-400",
  invalid: "text-red-700 dark:text-red-400",
};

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

/** Call records: filters, table and CSV download. Read-only for every role. */
export function CallRecordsPage() {
  const { t, i18n } = useTranslation();
  const [form, setForm] = useState<CallFilters>(() => emptyFilters());
  const { extensionError, numberError, rangeError } = filterErrors(form);
  // Typing in a field waits a moment; with an invalid filter the last list stays.
  const filters = useDebounced(form, 300);
  const enabled = isValid(filters);

  const key = JSON.stringify(filters);
  const [paging, setPaging] = useState({ key, page: 1 });
  const page = paging.key === key ? paging.page : 1;
  const setPage = (p: number) => setPaging({ key, page: p });

  const list = useQuery({
    queryKey: ["cdr", "list", filters, page],
    queryFn: () => callRecordsApi.list(filters, page, PAGE_SIZE),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
    enabled,
  });
  const summary = useQuery({
    queryKey: ["cdr", "summary", filters],
    queryFn: () => callRecordsApi.summary(filters),
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
    enabled,
  });
  const trunks = useQuery({ queryKey: ["trunks", "list"], queryFn: trunksApi.list });
  const menus = useQuery({ queryKey: ["menus", "list"], queryFn: menusApi.list });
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
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="me-auto text-2xl font-bold">{t("calls.title")}</h1>
        {enabled && (
          <a href={exportUrl} download className={btn.secondary}>
            {t("calls.export")}
          </a>
        )}
      </div>

      <form
        role="search"
        aria-label={t("calls.filter.title")}
        onSubmit={(e) => e.preventDefault()}
        className="grid gap-3 rounded-lg border border-slate-200 bg-white p-4 sm:grid-cols-3 lg:grid-cols-7 dark:border-slate-700 dark:bg-slate-800"
      >
        <Field id="cdr-from" label={t("calls.filter.from")}>
          <input
            id="cdr-from"
            type="date"
            className={inputClass}
            value={form.dayFrom}
            onChange={(e) => set("dayFrom", e.target.value)}
          />
        </Field>
        <Field id="cdr-to" label={t("calls.filter.to")} error={rangeError}>
          <input
            id="cdr-to"
            type="date"
            className={inputClass}
            value={form.dayTo}
            onChange={(e) => set("dayTo", e.target.value)}
            {...toAria}
          />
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
            onChange={(e) => set("result", e.target.value as CallResult | "")}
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
      </form>

      {s && (
        <p className="text-sm text-slate-600 dark:text-slate-300" data-testid="cdr-summary">
          {t("calls.summary", {
            total: num(s.total),
            answered: num(s.answered),
            inbound: num(s.inbound),
            outbound: num(s.outbound),
            internal: num(s.internal),
          })}
        </p>
      )}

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
              </tr>
            </thead>
            <tbody>
              {list.data?.items.map((call) => (
                <CallRow key={call.id} call={call} trunkLabel={trunkLabels.get(call.trunk)} menuNames={menuNames} />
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
      <p className="text-xs text-slate-500">{t("calls.refreshNote")}</p>
    </section>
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
}: {
  call: Call;
  trunkLabel: string | undefined;
  menuNames: Map<string, string>;
}) {
  const { t, i18n } = useTranslation();
  const when = call.start
    ? new Date(call.start).toLocaleString(i18n.language, { dateStyle: "short", timeStyle: "medium" })
    : NONE;
  const trunk = call.trunk ? (trunkLabel ?? call.trunk) : NONE;
  const talk = call.result === "answered" ? formatSeconds(call.talk) : NONE;
  // More than one record: several trunks tried, or several phones rung (groups, voicemail).
  const attempts =
    call.records > 1 ? t(call.trunk ? "calls.trunkAttempts" : "calls.attempts", { count: call.records }) : null;
  return (
    <tr className={rowClass} data-testid={`call-${call.id}`}>
      <td className="p-3 whitespace-nowrap">{when}</td>
      <td className="p-3">{t(`calls.direction.${call.direction}`)}</td>
      <td className="p-3 font-mono">
        <Ltr>{call.from_number || NONE}</Ltr>
      </td>
      <td className="p-3 font-mono">
        <Ltr>{call.to_number || NONE}</Ltr>
      </td>
      <td className="p-3" data-testid={`call-${call.id}-menus`}>
        <MenuPath call={call} menuNames={menuNames} />
      </td>
      <td className="p-3 font-mono">
        <Ltr>{call.extension || NONE}</Ltr>
      </td>
      <td className="p-3">{trunk}</td>
      <td className={`p-3 ${RESULT_CLASS[call.result]}`}>
        {t(`calls.result.${call.result}`)}
        {attempts && <span className="block text-xs text-slate-500">{attempts}</span>}
      </td>
      <td className="p-3 font-mono">
        <Ltr>{talk}</Ltr>
      </td>
    </tr>
  );
}

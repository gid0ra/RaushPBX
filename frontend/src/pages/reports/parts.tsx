import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type Range, reportsApi } from "../../api/reports";
import { DownloadButton } from "../../components/Calculating";
import { DateField } from "../../components/DateField";
import { btn, inputClass } from "../../components/Dialog";
import { card, describedBy, Field, type Tone, TONES } from "../../components/Form";
import { pbxZone } from "../../format";
import { pageTitle } from "../../i18n";
import { coverage, dayCount, MAX_DAYS, type PeriodState, type Preset, presetRange, PRESETS } from "./period";
import { useNumbers } from "./numbers";
import { PageHead } from "../../components/PageHead";

export const NONE = "–";
// Keeps "77%" in order after Persian words.
const [ISOLATE, END] = ["\u2068", "\u2069"];
const linkClass = "text-link underline-offset-4 hover:underline";

/** A number that leads to its calls. Nothing to show: no link. */
export function Calls({ to, n, children }: { to: string; n: number; children?: ReactNode }) {
  const { num } = useNumbers();
  if (!n) return <>{children ?? num(n)}</>;
  return (
    <Link to={to} className={linkClass}>
      {children ?? num(n)}
    </Link>
  );
}

/** Filter: one queue, or all. */
export function QueueField({
  queues,
  number,
  onChange,
}: {
  queues: { number: string; name: string }[];
  number: string;
  onChange: (number: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <Field id="report-queue" label={t("reports.queue")}>
      <select id="report-queue" className={inputClass} value={number} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("reports.allQueues")}</option>
        {number && !queues.some((q) => q.number === number) && <option value={number}>{number}</option>}
        {queues.map((q) => (
          <option key={q.number} value={q.number}>
            {q.name ? t("reports.named", { name: q.name, number: q.number }) : q.number}
          </option>
        ))}
      </select>
    </Field>
  );
}

/** Title, period and export of a report page. */
export function ReportHead({
  title,
  period,
  since,
  children,
}: {
  /** With number and name of the queue or extension: it is also the name of the PDF file. */
  title: string;
  period: PeriodState;
  /** From when on the compared numbers are stored; undefined while it loads, false = the page
   * compares nothing. */
  since: string | null | undefined | false;
  /** More filters, such as the queue. */
  children?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const { range, before, setRange } = period;
  const { day } = useNumbers();
  const [draft, setDraft] = useState<Range | null>(null);
  const shown = draft ?? range;
  const bad = !shown.from || !shown.to || shown.from > shown.to;
  const long = !bad && dayCount(shown) > MAX_DAYS;
  const preset = PRESETS.find((p) => {
    const r = presetRange(p, i18n.language);
    return r.from === shown.from && r.to === shown.to;
  });
  const error = bad ? "calls.filter.rangeInvalid" : long ? "errors.report.period_too_long" : undefined;

  function change(next: Range) {
    const ok = next.from && next.to && next.from <= next.to && dayCount(next) <= MAX_DAYS;
    setDraft(ok ? null : next);
    if (ok) setRange(next);
  }
  const toAria = describedBy("report-to", error);
  usePrintLook();
  const past = since === false || since === undefined ? "all" : coverage(before, since);
  // The browser offers the title of the page as the name of the PDF file.
  const fileName = `${title} ${t("reports.period", { from: day(range.from), to: day(range.to) })}`;
  useEffect(() => {
    document.title = fileName;
    return () => {
      document.title = pageTitle();
    };
  }, [fileName]);

  return (
    <header className="space-y-4">
      <PageHead
        title={title}
        sub={
          <>
            {t("reports.period", { from: day(range.from), to: day(range.to) })} {"· "}
            <bdi dir="ltr">{pbxZone()}</bdi>
          </>
        }
      >
        <DownloadButton
          url={reportsApi.excelUrl(range, i18n.language)}
          name={`report-${range.from}-${range.to}.xlsx`}
          label={t("reports.excel")}
        />
        <button type="button" className={btn.secondary} onClick={() => window.print()}>
          {t("reports.print")}
        </button>
      </PageHead>
      <form
        role="search"
        aria-label={t("reports.filter")}
        onSubmit={(e) => e.preventDefault()}
        className={`${card} grid gap-3 p-5 sm:grid-cols-2 lg:grid-cols-4 print:hidden`}
      >
        <Field id="report-preset" label={t("reports.preset")}>
          <select
            id="report-preset"
            className={inputClass}
            value={preset ?? ""}
            onChange={(e) => change(presetRange(e.target.value as Preset, i18n.language))}
          >
            {!preset && <option value="">{t("reports.preset.custom")}</option>}
            {PRESETS.map((p) => (
              <option key={p} value={p}>
                {t(`reports.preset.${p}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="report-from" label={t("calls.filter.from")}>
          <DateField id="report-from" value={shown.from} onChange={(from) => change({ ...shown, from })} />
        </Field>
        <Field id="report-to" label={t("calls.filter.to")} error={error}>
          <DateField
            id="report-to"
            value={shown.to}
            onChange={(to) => change({ ...shown, to })}
            {...toAria}
          />
        </Field>
        {children}
      </form>
      {since !== false && (
        <p className="text-[0.8125rem] text-muted" data-testid="compared">
          {t(past === "all" ? "reports.before" : past === "part" ? "reports.beforePart" : "reports.beforeNone", {
            from: day(before.from),
            to: day(before.to),
          })}
        </p>
      )}
    </header>
  );
}

/** On paper: the light colours, and the table of every chart. */
function usePrintLook() {
  useEffect(() => {
    let undo = () => {};
    const begin = () => {
      const root = document.documentElement;
      const dark = root.classList.contains("dark");
      const closed = [...document.querySelectorAll<HTMLDetailsElement>("main details:not([open])")];
      root.classList.remove("dark");
      closed.forEach((d) => (d.open = true));
      undo = () => {
        root.classList.toggle("dark", dark);
        closed.forEach((d) => (d.open = false));
      };
    };
    const end = () => undo();
    window.addEventListener("beforeprint", begin);
    window.addEventListener("afterprint", end);
    return () => {
      window.removeEventListener("beforeprint", begin);
      window.removeEventListener("afterprint", end);
    };
  }, []);
}

/** The main numbers, each in its card. */
export function Kpis({ children }: { children: ReactNode }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6 print:grid-cols-6 print:gap-2">
      {children}
    </div>
  );
}

export function Kpi({
  title,
  tone,
  value,
  before,
  to,
  note,
  testId,
}: {
  title: string;
  tone: Tone;
  /** null = nothing is stored about it: "no data", never 0. */
  value: string | null;
  /** The same number in the period before; undefined while it loads, or when the head of the page
   * says that there is nothing to compare with. */
  before: string | null | undefined;
  to?: string;
  note?: string;
  testId: string;
}) {
  const { t } = useTranslation();
  return (
    <div data-testid={testId} className={`min-w-0 rounded-card px-4 py-4 print:px-3 print:py-2 ${TONES[tone]}`}>
      <h2 className="font-semibold">{title}</h2>
      <p className="text-3xl leading-snug font-bold text-ink print:text-lg">
        {value === null ? (
          <span className="text-base font-normal">{t("reports.noData")}</span>
        ) : to ? (
          <Link to={to} className="underline-offset-4 hover:underline">
            {value}
          </Link>
        ) : (
          value
        )}
      </p>
      <p className="text-[0.8125rem]">
        {before !== undefined && t("reports.was", { value: `${ISOLATE}${before ?? t("reports.noData")}${END}` })}
      </p>
      {note && <p className="text-[0.8125rem]">{note}</p>}
    </div>
  );
}

export type Series = { label: string; fill: string };
export type Bar = {
  key: string;
  /** Under the bar; empty = not every bar has room for one. */
  tick: string;
  /** In the table and on hover. */
  label: string;
  /** One for each series; null = nothing is stored. */
  values: number[] | null;
  /** The calls of each value. */
  links?: (string | undefined)[];
};

const HEIGHT = 168;

/** Stacked columns with a table of the same values under them. */
export function Columns({
  title,
  series,
  bars,
  first,
  format,
  empty,
}: {
  title: string;
  series: Series[];
  bars: Bar[];
  /** Heading of the first column of the table. */
  first: string;
  format?: (n: number) => string;
  empty: string;
}) {
  const { t } = useTranslation();
  const { num } = useNumbers();
  const show = format ?? num;
  const sum = (b: Bar) => b.values?.reduce((a, v) => a + v, 0) ?? 0;
  const most = Math.max(1, ...bars.map(sum));
  const labelled = bars.length <= 31 && !format;
  if (!bars.some((b) => sum(b) > 0))
    return <p className="text-muted">{bars.some((b) => b.values) ? empty : t("reports.noData")}</p>;
  return (
    // On paper the table stands beside the chart, so that both fit on one page.
    <div className="space-y-3 print:grid print:grid-cols-[3fr_2fr] print:items-start print:gap-8 print:space-y-0">
      <figure className="space-y-3">
        {series.length > 1 && <Legend series={series} />}
        <div aria-hidden="true" className="flex items-end gap-px overflow-x-auto overflow-y-hidden px-1 pt-1 sm:gap-1 print:gap-px print:overflow-visible">
          {bars.map((b) => (
            <div
              key={b.key}
              title={
                b.values
                  ? [b.label, ...series.map((s, i) => t("reports.line", { name: s.label, n: show(b.values![i]) }))].join("\n")
                  : t("reports.line", { name: b.label, n: t("reports.noData") })
              }
              className="flex min-w-1.5 flex-1 flex-col items-center rounded-md hover:bg-key"
            >
              {labelled && <span className="text-xs text-ink2">{sum(b) > 0 ? show(sum(b)) : "\u00a0"}</span>}
              <span className="flex w-full max-w-8 flex-col gap-0.5 overflow-hidden rounded-t-md">
                {series
                  .map((s, i) => ({ ...s, n: b.values?.[i] ?? 0 }))
                  .filter((s) => s.n > 0)
                  .reverse()
                  .map((s) => (
                    <span key={s.label} className={`block ${s.fill}`} style={{ height: Math.max(2, (s.n / most) * HEIGHT) }} />
                  ))}
              </span>
              <span className="w-full border-t border-line pt-1 text-center text-xs whitespace-nowrap text-muted">
                {b.tick || "\u00a0"}
              </span>
            </div>
          ))}
        </div>
      </figure>
      <TableBelow title={title} first={first} series={series} bars={bars} show={show} />
    </div>
  );
}

/** Weekdays and hours: the more, the darker, with the number in every cell. */
export function WeekMap({
  hours,
  value,
  link,
  show,
}: {
  hours: number[];
  /** null = this weekday is not in the period, or nothing is stored about it. */
  value: (weekday: number, hour: number) => number | null;
  link: (weekday: number, hour: number) => string;
  show?: (n: number) => string;
}) {
  const { t, i18n } = useTranslation();
  const { num } = useNumbers();
  const week = i18n.language === "fa" ? [6, 7, 1, 2, 3, 4, 5] : [1, 2, 3, 4, 5, 6, 7];
  // 1 January 2024 was a Monday.
  const weekday = (d: number) =>
    new Date(Date.UTC(2024, 0, d)).toLocaleDateString(i18n.language, { weekday: "long", timeZone: "UTC" });
  const most = Math.max(...week.flatMap((d) => hours.map((h) => value(d, h) ?? 0))) || 1;
  return (
    <div className="overflow-x-auto print:overflow-visible">
      <table className="w-full border-separate border-spacing-0.5 text-center">
        <caption className="sr-only">{t("reports.weekCaption")}</caption>
        <thead>
          <tr>
            <td />
            {hours.map((h) => (
              <th key={h} scope="col" className="p-1 text-xs font-normal text-muted">
                {num(h)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {week.map((d) => (
            <tr key={d}>
              <th scope="row" className="p-1 text-start font-normal whitespace-nowrap">
                {weekday(d)}
              </th>
              {hours.map((h) => {
                const n = value(d, h);
                return (
                  <td
                    key={h}
                    data-testid={`cell-${d}-${h}`}
                    className="min-w-9 rounded-sm bg-key"
                    // Not more than this share: the number on it stays readable in both themes.
                    style={
                      n
                        ? { background: `color-mix(in srgb, var(--rp-chart1) ${8 + (n / most) * 37}%, var(--rp-panel))` }
                        : undefined
                    }
                  >
                    {n ? (
                      <Link to={link(d, h)} className="block py-2 underline-offset-4 hover:underline">
                        {(show ?? num)(n)}
                      </Link>
                    ) : (
                      <span className="block py-2 text-muted">{n === null ? NONE : num(0)}</span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Legend({ series }: { series: Series[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 text-[0.8125rem] text-ink2">
      {series.map((s) => (
        <li key={s.label} className="flex items-center gap-1.5">
          <span aria-hidden="true" className={`size-2.5 rounded-xs ${s.fill}`} />
          {s.label}
        </li>
      ))}
    </ul>
  );
}

function TableBelow({
  title,
  first,
  series,
  bars,
  show,
}: {
  title: string;
  first: string;
  series: Series[];
  bars: Bar[];
  show: (n: number) => string;
}) {
  const { t } = useTranslation();
  return (
    <details>
      <summary className="w-fit cursor-pointer py-1 text-link print:hidden">{t("reports.asTable")}</summary>
      <Table caption={title} head={[first, ...series.map((s) => s.label)]}>
        {bars.map((b) => (
          <tr key={b.key} className={`border-t border-line ${b.values ? "" : "print:hidden"}`} data-testid={`row-${b.key}`}>
            <th scope="row" className="p-2 text-start font-normal">
              {b.label}
            </th>
            {series.map((s, i) => (
              <td key={s.label} className="p-2">
                {!b.values ? (
                  <span className="text-muted">{t("reports.noData")}</span>
                ) : b.links?.[i] ? (
                  <Calls to={b.links[i]} n={b.values[i]}>
                    {show(b.values[i])}
                  </Calls>
                ) : (
                  show(b.values[i])
                )}
              </td>
            ))}
          </tr>
        ))}
      </Table>
    </details>
  );
}

export function Table({
  caption,
  head,
  sorted,
  children,
}: {
  /** Read out only: the title of the box says the same. */
  caption: string;
  head: ReactNode[];
  /** The column the rows are in order of. */
  sorted?: { column: number; down: boolean };
  children: ReactNode;
}) {
  return (
    <div className="overflow-x-auto print:overflow-visible">
      <table className="w-full">
        <caption className="sr-only">{caption}</caption>
        <thead className="text-ink2">
          <tr>
            {head.map((h, i) => (
              <th
                key={i}
                scope="col"
                className="p-2 text-start font-medium"
                aria-sort={sorted?.column === i ? (sorted.down ? "descending" : "ascending") : undefined}
              >
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

/** Rows with a bar, a number and a share: where something went. */
export function Shares({
  title,
  rows,
  fill,
  empty,
}: {
  title: string;
  rows: { key: string; label: string; n: number; to?: string }[];
  fill: string;
  empty: string;
}) {
  const { num, percent } = useNumbers();
  const total = rows.reduce((a, r) => a + r.n, 0);
  if (!total) return <p className="text-muted">{empty}</p>;
  return (
    <ul aria-label={title} className="space-y-2.5">
      {rows.map((r) => (
        <li key={r.key} data-testid={`share-${r.key}`} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1">
          <span>{r.label}</span>
          <span>
            {r.to ? <Calls to={r.to} n={r.n} /> : num(r.n)}{" "}
            <span className="text-muted">({percent(r.n, total)})</span>
          </span>
          <span aria-hidden="true" className="col-span-full h-2.5 overflow-hidden rounded-full bg-key">
            <span className={`block h-full rounded-full ${fill}`} style={{ width: `${(r.n / total) * 100}%` }} />
          </span>
        </li>
      ))}
    </ul>
  );
}

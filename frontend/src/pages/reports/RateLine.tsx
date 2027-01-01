import { useTranslation } from "react-i18next";

import { useNumbers } from "./numbers";
import { Calls, NONE, Table } from "./parts";

export type Point = {
  key: string;
  tick: string;
  label: string;
  /** The rate is part / whole; null = nothing is stored. */
  counts: { part: number; whole: number } | null;
  /** The first number of the table, when it is not the part. */
  firstNumber?: number;
  /** The second number of the table, and the calls of both. */
  second: number;
  links: [string, string];
  /** Not finished yet, or only a part of it is stored. */
  open?: boolean;
};

const HEIGHT = 150;

/** A percentage (or an average, with ``show`` and ``scale``) over time, with the numbers it comes from in a table under it. */
export function RateLine({
  title,
  first,
  heads,
  points,
  empty,
  labels = 8,
  last,
  show,
  scale,
}: {
  title: string;
  /** Headings of the table: the days or weeks, and both numbers. */
  first: string;
  heads: [string, string];
  points: Point[];
  empty: string;
  /** So many numbers fit side by side. */
  labels?: number;
  /** Heading of the rate. */
  last?: string;
  /** The rate as text; a percentage if not given. */
  show?: (part: number, whole: number) => string;
  /** Lowest and highest value; if not given, up to 100% from a little under the lowest one. */
  scale?: [number, number];
}) {
  const { t } = useTranslation();
  const { num, percent } = useNumbers();
  const text = show ?? percent;
  const rates = points.map((p) => (p.counts?.whole ? p.counts.part / p.counts.whole : null));
  const known = rates.filter((r) => r !== null);
  if (!known.length)
    return <p className="text-muted">{points.some((p) => p.counts) ? empty : t("reports.noData")}</p>;
  // The scale begins under the lowest value and says where.
  const [low, high] = scale ?? [Math.max(0, Math.floor(Math.min(...known) * 10 - 1) / 10), 1];
  const x = (i: number) => ((i + 0.5) / points.length) * 100;
  const y = (rate: number) => ((rate - low) / (high - low)) * 100;
  const every = Math.ceil(points.length / labels);
  // A point without calls is a gap, not a line down to zero.
  const lines: string[][] = [[]];
  rates.forEach((r, i) => (r === null ? lines.push([]) : lines[lines.length - 1].push(`${x(i)},${100 - y(r)}`)));

  return (
    <div className="space-y-3 print:grid print:grid-cols-[3fr_2fr] print:items-start print:gap-8 print:space-y-0">
      <figure className="space-y-1">
        <div aria-hidden="true" className="flex gap-2 overflow-x-auto overflow-y-hidden print:overflow-visible">
          <div className="mt-6 flex shrink-0 flex-col justify-between text-xs text-muted" style={{ height: HEIGHT }}>
            <span className="-translate-y-1/2">{scale ? num(high) : percent(high, 1)}</span>
            <span className="translate-y-1/2">{scale ? num(low) : percent(low, 1)}</span>
          </div>
          <div className="mt-6 flex-1" style={{ minWidth: Math.min(points.length, labels) * 46 }}>
            <div className="relative border-y border-line" style={{ height: HEIGHT }}>
              <svg
                viewBox="0 0 100 100"
                preserveAspectRatio="none"
                className="absolute inset-0 size-full overflow-visible stroke-chart1 rtl:-scale-x-100"
              >
                {lines.map((l, i) => (
                  <polyline key={i} points={l.join(" ")} fill="none" strokeWidth={2.5} vectorEffect="non-scaling-stroke" />
                ))}
              </svg>
              {points.map((p, i) => {
                const rate = rates[i];
                if (rate === null || !p.counts) return null;
                const { part: n, whole: all } = p.counts;
                // In a dip the line would run through the number above the point.
                const dip = [rates[i - 1], rates[i + 1]].every((r) => r != null && r > rate) && y(rate) > 15;
                return (
                  <span
                    key={p.key}
                    className="absolute size-0"
                    style={{ insetInlineStart: `${x(i)}%`, bottom: `${y(rate)}%` }}
                  >
                    <span
                      title={`${p.label}\n${show ? text(n, all) : t("reports.rateOf", { rate: text(n, all), n: num(n), all: num(all) })}`}
                      className={`absolute -start-1.5 -top-1.5 size-3 rounded-full border-2 border-chart1 ${p.open ? "bg-panel" : "bg-chart1"}`}
                    />
                    {i % every === 0 && (
                      <span className={`absolute -start-5 w-10 text-center text-xs text-ink2 ${dip ? "top-2" : "bottom-2"}`}>{text(n, all)}</span>
                    )}
                  </span>
                );
              })}
            </div>
            <div className="flex pt-2">
              {points.map((p, i) => (
                <span key={p.key} className="flex min-w-0 flex-1 justify-center text-xs whitespace-nowrap text-muted">
                  {i % every === 0 && p.tick}
                  {i % every === 0 && p.open && p.tick && "*"}
                </span>
              ))}
            </div>
          </div>
        </div>
        {points.some((p) => p.open && p.counts) && (
          <figcaption className="text-[0.8125rem] text-muted">{t("reports.openNote")}</figcaption>
        )}
      </figure>
      <details>
        <summary className="w-fit cursor-pointer py-1 text-link print:hidden">{t("reports.asTable")}</summary>
        <Table caption={title} head={[first, ...heads, last ?? t("reports.rate")]}>
          {points.map((p) => (
            <tr key={p.key} className={`border-t border-line ${p.counts ? "" : "print:hidden"}`} data-testid={`row-${p.key}`}>
              <th scope="row" className="p-2 text-start font-normal">
                {p.label}
                {p.open && "*"}
              </th>
              {p.counts ? (
                <>
                  <td className="p-2">
                    <Calls to={p.links[0]} n={p.firstNumber ?? p.counts.part} />
                  </td>
                  <td className="p-2">
                    <Calls to={p.links[1]} n={p.second} />
                  </td>
                  <td className="p-2">{p.counts.whole ? text(p.counts.part, p.counts.whole) : NONE}</td>
                </>
              ) : (
                <td className="p-2 text-muted" colSpan={3}>
                  {t("reports.noData")}
                </td>
              )}
            </tr>
          ))}
        </Table>
      </details>
    </div>
  );
}

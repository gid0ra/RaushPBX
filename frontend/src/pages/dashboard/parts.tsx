import type { ReactNode } from "react";

import { card } from "../../components/Form";

/** A titled box of the dashboard. */
export function Panel({
  title,
  side,
  children,
  testId,
  className = "",
}: {
  title: string;
  /** Next to the title: a legend or a link. */
  side?: ReactNode;
  children: ReactNode;
  testId?: string;
  className?: string;
}) {
  return (
    <section data-testid={testId} className={`${card} min-w-0 space-y-3 px-5 py-4 ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <h2 className="text-base font-semibold">{title}</h2>
        {side}
      </div>
      {children}
    </section>
  );
}

/** One number of the strip at the top. */
export function Stat({
  title,
  value,
  of,
  tone = "",
  children,
  testId,
}: {
  title: string;
  value: ReactNode;
  /** Smaller, after the number: "of 26". */
  of?: string;
  tone?: string;
  children?: ReactNode;
  testId: string;
}) {
  return (
    <div data-testid={testId} className="min-w-40 flex-1 bg-panel px-4 py-4">
      <h2 className="text-muted">{title}</h2>
      <p className={`text-3xl leading-snug font-bold ${tone}`}>
        {value}
        {of && <span className="ms-2 text-base font-normal text-muted">{of}</span>}
      </p>
      <div className="text-[0.8125rem] text-muted">{children}</div>
    </div>
  );
}

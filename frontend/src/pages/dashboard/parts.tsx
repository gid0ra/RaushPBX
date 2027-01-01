import type { ReactNode } from "react";
import { Link } from "react-router";

import { card, type Tone, TONES } from "../../components/Form";
import { Icon } from "../../components/Icon";

/** A titled box of the dashboard and the reports. */
export function Panel({
  title,
  sub,
  side,
  children,
  testId,
  className = "",
}: {
  title: string;
  /** Under the title: what it shows. */
  sub?: ReactNode;
  /** Next to the title: a legend or a link. */
  side?: ReactNode;
  children: ReactNode;
  testId?: string;
  className?: string;
}) {
  return (
    <section data-testid={testId} className={`${card} min-w-0 space-y-3 p-5 ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <div>
          <h2 className="text-[1.0625rem] font-semibold">{title}</h2>
          {sub && <p className="text-[0.8125rem] text-muted">{sub}</p>}
        </div>
        {side}
      </div>
      {children}
    </section>
  );
}

/** One number in a card with a soft colour. */
export function Stat({
  title,
  icon,
  tone,
  value,
  to,
  children,
  testId,
}: {
  title: string;
  /** Path of a 24 x 24 icon. */
  icon?: string;
  tone: Tone;
  value: ReactNode;
  /** The calls behind the number. */
  to?: string;
  children?: ReactNode;
  testId: string;
}) {
  return (
    <div data-testid={testId} className={`min-w-0 rounded-card px-4 py-4 sm:px-5 ${TONES[tone]}`}>
      <div className="flex items-center gap-2.5">
        {icon && <Icon path={icon} size={20} />}
        <h2 className="text-[0.9375rem] font-semibold">{title}</h2>
      </div>
      <p className="text-4xl leading-snug font-bold text-ink print:text-xl">
        {to ? (
          <Link to={to} className="underline-offset-4 hover:underline">
            {value}
          </Link>
        ) : (
          value
        )}
      </p>
      <div className="text-[0.8125rem]">{children}</div>
    </div>
  );
}

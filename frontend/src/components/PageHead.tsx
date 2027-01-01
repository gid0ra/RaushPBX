import type { ReactNode } from "react";

import { card } from "./Form";
import { Logo } from "./Logo";
import { ThemeButton } from "./ThemeToggle";

/** The card at the top of a page: its title, what it is about (a day, a period) and its buttons. */
export function PageHead({ title, sub, children }: { title: string; sub?: ReactNode; children?: ReactNode }) {
  return (
    <div className={`${card} flex flex-wrap items-center gap-2.5 px-5 py-3 print:border-0! print:p-0`}>
      <span className="hidden print:block">
        <Logo size={40} />
      </span>
      <div className="me-auto min-w-0">
        <h1 className="text-[1.375rem] leading-normal font-bold wrap-anywhere">{title}</h1>
        {sub && <p className="text-[0.8125rem] text-muted">{sub}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2.5 print:hidden">
        {children}
        <ThemeButton />
      </div>
    </div>
  );
}

import { useTranslation } from "react-i18next";
import { NavLink, useSearchParams } from "react-router";

/** Links between pages that belong together. */
export function PageTabs({ label, pages }: { label: string; pages: { to: string; label: string }[] }) {
  const { t } = useTranslation();
  // The pages of the reports share their period.
  const [params] = useSearchParams();
  const period = new URLSearchParams();
  for (const key of ["from", "to"]) if (params.get(key)) period.set(key, params.get(key)!);
  return (
    <nav aria-label={label} className="mb-6 flex print:hidden gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--rp-line)]">
      {pages.map((page) => (
        <NavLink
          key={page.to}
          to={{ pathname: page.to, search: period.toString() }}
          end
          className={({ isActive }) =>
            `flex min-h-11 items-center whitespace-nowrap border-b-2 px-4 ${
              isActive ? "border-accent font-semibold text-ink" : "border-transparent text-ink2 hover:text-ink"
            }`
          }
        >
          {t(page.label)}
        </NavLink>
      ))}
    </nav>
  );
}

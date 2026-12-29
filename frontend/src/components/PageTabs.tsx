import { useTranslation } from "react-i18next";
import { NavLink } from "react-router";

/** Links between pages that belong together. */
export function PageTabs({ label, pages }: { label: string; pages: { to: string; label: string }[] }) {
  const { t } = useTranslation();
  return (
    <nav aria-label={label} className="mb-6 flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--rp-line)]">
      {pages.map((page) => (
        <NavLink
          key={page.to}
          to={page.to}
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

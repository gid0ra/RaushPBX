import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, useLocation, useSearchParams } from "react-router";

/** Links between pages that belong together. */
export function PageTabs({ label, pages }: { label: string; pages: { to: string; label: string }[] }) {
  const { t } = useTranslation();
  // The pages of the reports share their period.
  const [params] = useSearchParams();
  const period = new URLSearchParams();
  for (const key of ["from", "to"]) if (params.get(key)) period.set(key, params.get(key)!);
  // On a phone the open tab may be past the edge.
  const nav = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    nav.current?.querySelector("[aria-current]")?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [pathname]);
  return (
    <nav ref={nav} aria-label={label} className="mb-6 flex gap-1 print:hidden overflow-x-auto shadow-[inset_0_-1px_0_var(--rp-line)]">
      {pages.map((page) => (
        <NavLink
          key={page.to}
          to={{ pathname: page.to, search: period.toString() }}
          end
          className={({ isActive }) =>
            `flex min-h-11 items-center whitespace-nowrap border-b-2 px-4 -outline-offset-2 ${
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

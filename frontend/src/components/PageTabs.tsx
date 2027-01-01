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
    <nav ref={nav} aria-label={label} className="mb-4 flex gap-1 overflow-x-auto rounded-card bg-panel p-1.5 print:hidden">
      {pages.map((page) => (
        <NavLink
          key={page.to}
          to={{ pathname: page.to, search: period.toString() }}
          end
          className={({ isActive }) =>
            `flex min-h-11 items-center rounded-full px-4 whitespace-nowrap -outline-offset-2 ${
              isActive ? "bg-sel font-semibold text-on-sel" : "text-ink2 hover:bg-key"
            }`
          }
        >
          {t(page.label)}
        </NavLink>
      ))}
    </nav>
  );
}

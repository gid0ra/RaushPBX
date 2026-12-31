import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type { Me } from "../api/client";
import { INSTALLATION_KEY, installationApi } from "../api/installation";
import { Icon } from "./Icon";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { ThemeToggle } from "./ThemeToggle";

const entry = "flex min-h-11 w-full items-center gap-2.5 rounded-md px-2.5 text-start hover:bg-key";

/** The last row of the side menu: who is signed in. It opens a box above it. */
export function UserMenu({ user, onAbout, onLogout }: { user: Me; onAbout: () => void; onLogout: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const installation = useQuery({
    queryKey: INSTALLATION_KEY,
    queryFn: installationApi.get,
    staleTime: Infinity,
    enabled: open,
    retry: false,
  }).data;
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation(); // on a phone it does not close the side menu too
      setOpen(false);
      button.current?.focus();
    };
    const onOutside = (e: Event) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onOutside, true);
    document.addEventListener("focusin", onOutside);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onOutside, true);
      document.removeEventListener("focusin", onOutside);
    };
  }, [open]);

  return (
    <div ref={root} className="relative mt-auto border-t border-line pt-2">
      <button
        ref={button}
        type="button"
        aria-label={t("nav.userMenu", { name: user.username })}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
        className={`flex min-h-13 w-full items-center gap-2.5 rounded-md px-2.5 text-start hover:bg-key ${open ? "bg-key" : ""}`}
      >
        <span
          aria-hidden="true"
          className="flex size-8.5 shrink-0 items-center justify-center rounded-full bg-sel font-semibold text-on-sel"
        >
          {[...user.username][0]?.toUpperCase()}
        </span>
        <span className="min-w-0 flex-1 leading-snug">
          <span dir="ltr" data-testid="current-user" className="block truncate font-semibold rtl:text-right">
            {user.username}
          </span>
          <span className="block text-xs text-faint">{t(`role.${user.role}`)}</span>
        </span>
        <Icon path={open ? "M7 10l5 5 5-5" : "M7 14l5-5 5 5"} />
      </button>
      {/* After the button in the page, so Tab goes from it into the box. */}
      {open && (
        <div
          id={id}
          role="group"
          aria-label={t("nav.userMenu", { name: user.username })}
          className="absolute inset-x-0 bottom-full z-10 mb-2 flex max-h-[calc(100vh-6rem)] flex-col gap-2.5 overflow-y-auto rounded-xl border border-line bg-panel p-2.5 shadow-xl"
        >
          {installation && (
            <p data-testid="installation-name" className="border-b border-line pb-2">
              <span className="block text-xs text-faint">{t("installation.server")}</span>
              <bdi className="wrap-anywhere font-semibold">{installation.name || installation.host_name}</bdi>
            </p>
          )}
          <div className="space-y-1.5">
            <span aria-hidden="true" className="block text-xs text-faint">
              {t("theme.label")}
            </span>
            <ThemeToggle />
          </div>
          <div className="space-y-1.5">
            <span aria-hidden="true" className="block text-xs text-faint">
              {t("language.label")}
            </span>
            <LanguageSwitcher />
          </div>
          <div className="border-t border-line pt-1.5">
            <button
              type="button"
              className={entry}
              onClick={() => {
                setOpen(false);
                button.current?.focus(); // the dialog gives the focus back to it
                onAbout();
              }}
            >
              <Icon path="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 8v.01" />
              {t("about.title")}
            </button>
            <button
              type="button"
              className={`${entry} text-bad`}
              onClick={() => {
                setOpen(false);
                onLogout();
              }}
            >
              <Icon path="M10 4H5v16h5M14 8l4 4-4 4M18 12H9" />
              {t("auth.logout")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

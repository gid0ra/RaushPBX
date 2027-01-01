import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type { Me } from "../api/client";
import { useAuth } from "../auth";
import { INSTALLATION_KEY, installationApi } from "../api/installation";
import { Icon } from "./Icon";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { ThemeToggle } from "./ThemeToggle";

const entry = "flex min-h-11 w-full items-center gap-2.5 rounded-md px-2.5 text-start hover:bg-key";

/** The last row of the side menu: who is signed in. It opens a box above it, or beside the narrow menu. */
export function UserMenu({
  user,
  onPassword,
  onAbout,
  onLogout,
}: {
  user: Me;
  onPassword: () => void;
  onAbout: () => void;
  onLogout: () => void;
}) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const installation = useQuery({
    queryKey: INSTALLATION_KEY,
    queryFn: installationApi.get,
    staleTime: Infinity,
    enabled: open && can("settings.view"),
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
    <div ref={root} className="relative mt-auto pt-1">
      <button
        ref={button}
        type="button"
        aria-label={t("nav.userMenu", { name: user.username })}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
        className={`on-side flex min-h-13 w-full items-center gap-2.5 rounded-lg px-2.5 text-start hover:text-side-on lg:flex-col lg:gap-1 lg:px-1 lg:py-1.5 lg:text-center ${open ? "bg-side-sel text-side-on" : ""}`}
      >
        <span
          aria-hidden="true"
          className="flex size-8.5 shrink-0 items-center justify-center rounded-full bg-side-sel font-semibold text-side-on"
        >
          {[...user.username][0]?.toUpperCase()}
        </span>
        <span className="min-w-0 flex-1 leading-snug lg:w-full">
          <span dir="ltr" data-testid="current-user" className="block truncate font-semibold max-lg:rtl:text-right lg:text-[0.8125rem]">
            {user.username}
          </span>
          <span className="block text-xs lg:sr-only">{user.role_name ?? t(`role.${user.role}`)}</span>
        </span>
        <span className="lg:hidden">
          <Icon path={open ? "M7 10l5 5 5-5" : "M7 14l5-5 5 5"} />
        </span>
      </button>
      {/* After the button in the page, so Tab goes from it into the box. */}
      {open && (
        <div
          id={id}
          role="group"
          aria-label={t("nav.userMenu", { name: user.username })}
          className="absolute inset-x-0 bottom-full z-10 mb-2 flex max-h-[calc(100vh-6rem)] flex-col gap-2.5 overflow-y-auto rounded-lg border border-line bg-panel p-2.5 text-ink shadow-xl lg:inset-x-auto lg:start-full lg:bottom-0 lg:ms-3 lg:mb-0 lg:w-68"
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
                button.current?.focus();
                onPassword();
              }}
            >
              <Icon path="M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3" />
              {t("password.title")}
            </button>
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

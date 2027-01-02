import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { useTranslation } from "react-i18next";
import { Link, Outlet, useLocation, useNavigate } from "react-router";

import { installationApi, PUBLIC_INSTALLATION_KEY } from "../api/installation";
import { useAuth } from "../auth";
import { useInstallationName } from "../i18n";
import { type MenuEntry, menuFor } from "../menu";
import { PAGE_PERMISSION } from "../permissions";
import { About, LegalLinks } from "./About";
import { Icon } from "./Icon";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { BrandName, Logo } from "./Logo";
import { OwnPassword } from "./OwnPassword";
import { PageTabs } from "./PageTabs";
import { ThemeToggle } from "./ThemeToggle";
import { UserMenu } from "./UserMenu";

const iconButton = "flex h-11 w-11 shrink-0 items-center justify-center rounded-md hover:bg-side-sel";

/**
 * Signed in: the menu at the side, an icon with a short name for each entry. On small screens a
 * button opens the whole menu, with every page under its entry. Otherwise (sign-in, first
 * setup) only a bar with the language and the theme. The page keeps its place in the tree, so
 * nothing typed is lost when the sign-in state becomes known.
 */
export function Layout() {
  const { t } = useTranslation();
  const { user, loading, can, logout } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const [about, setAbout] = useState(false);
  const [password, setPassword] = useState(false);
  const [logoutFailed, setLogoutFailed] = useState(false);
  const openButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const main = useRef<HTMLElement>(null);

  // An error does not matter: then there is no name and no band.
  const installation = useQuery({
    queryKey: PUBLIC_INSTALLATION_KEY,
    queryFn: installationApi.public,
    staleTime: Infinity,
    retry: false,
  }).data;
  useInstallationName(installation?.name ?? "");

  const groups = menuFor((page) => can(PAGE_PERMISSION[page]));
  const current = groups.flatMap((g) => g.entries).find((e) => e.pages.some((p) => p.to === pathname));

  /** The page behind the open menu takes no focus, so it is closed first. */
  function closeMenu(next: HTMLElement | null = openButton.current) {
    flushSync(() => setOpen(false));
    next?.focus();
  }

  // The open menu on a small screen: Escape closes it, and so does a screen that became wide.
  useEffect(() => {
    if (!open) return;
    closeButton.current?.focus();
    const wide = window.matchMedia?.("(min-width: 64rem)");
    const close = () => setOpen(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeMenu();
    };
    document.addEventListener("keydown", onKey);
    wide?.addEventListener?.("change", close);
    return () => {
      document.removeEventListener("keydown", onKey);
      wide?.removeEventListener?.("change", close);
    };
  }, [open]);


  async function onLogout() {
    setLogoutFailed(false);
    try {
      await logout();
    } catch {
      setOpen(false);
      setLogoutFailed(true);
      return;
    }
    setOpen(false);
    navigate("/login", { replace: true });
  }

  return (
    <div className="min-h-screen bg-canvas text-ink lg:flex print:block print:min-h-0 print:bg-transparent">
      {user && (
        <a
          href="#main"
          className="sr-only z-50 rounded-md bg-panel px-4 py-3 focus:not-sr-only focus:fixed focus:start-2 focus:top-2"
          onClick={(e) => {
            e.preventDefault();
            main.current?.focus();
          }}
        >
          {t("nav.skip")}
        </a>
      )}
      {user && open && <div className="fixed inset-0 z-30 bg-scrim lg:hidden" onClick={() => closeMenu()} />}
      {user && (
        <aside
          id="side-menu"
          className={`${open ? "flex" : "hidden"} fixed inset-y-0 start-0 z-40 w-72 max-w-[85vw] flex-col gap-2 bg-side p-3 text-side-ink print:hidden! lg:sticky lg:inset-y-4 lg:z-30 lg:ms-4 lg:flex lg:h-[calc(100vh-2rem)] lg:w-25 lg:shrink-0 lg:rounded-card lg:px-2`}
        >
          <div className="on-side flex items-center justify-between lg:justify-center">
            <span className="flex items-center gap-2.5 ps-1 text-side-on lg:flex-col lg:gap-1 lg:ps-0 lg:pt-1 lg:pb-2">
              <Logo size={36} white />
              <BrandName name={t("app.name")} className="text-lg lg:text-[0.9375rem]" />
            </span>
            <button
              ref={closeButton}
              type="button"
              className={`${iconButton} lg:hidden`}
              aria-label={t("nav.close")}
              onClick={() => closeMenu()}
            >
              <Icon path="M6 6l12 12M18 6L6 18" />
            </button>
          </div>
          {/* The padding leaves room for the focus ring. */}
          <nav
            aria-label={t("nav.main")}
            className="on-side -m-1 flex min-h-0 flex-col gap-3 overflow-y-auto p-1 [scrollbar-width:thin] lg:gap-1"
          >
            {groups.map((group) => (
              <div key={group.label} role="group" aria-label={t(group.label)} className="flex flex-col gap-1">
                {group.entries.map((entry) => {
                  const here = entry.label === current?.label;
                  return open ? (
                    <FullEntry key={entry.label} entry={entry} here={here} pathname={pathname} onChoose={() => closeMenu(main.current)} />
                  ) : (
                    <Link
                      key={entry.label}
                      to={entry.pages[0].to}
                      aria-label={t(entry.label)}
                      aria-current={here ? "page" : undefined}
                      className={`flex min-h-15 flex-col items-center justify-center gap-0.5 rounded-lg px-1 py-1 text-center text-[0.8125rem] leading-tight ${
                        here ? "bg-side-sel font-semibold text-side-on" : "hover:text-side-on"
                      }`}
                    >
                      <Icon path={entry.icon} size={22} />
                      {t(entry.short ?? entry.label)}
                    </Link>
                  );
                })}
              </div>
            ))}
          </nav>
          <UserMenu
            user={user}
            onPassword={() => {
              if (open) closeMenu();
              setPassword(true);
            }}
            onAbout={() => {
              if (open) closeMenu();
              setAbout(true);
            }}
            onLogout={onLogout}
          />
        </aside>
      )}
      <div className="min-w-0 flex-1" inert={open}>
        {/* Stays in sight when the page scrolls. */}
        <div className={`print:hidden ${user ? "sticky top-0 z-20" : ""}`}>
        {installation?.test && (
          <p data-testid="test-installation" className="bg-warn-soft px-4 py-1.5 text-center text-sm font-semibold text-on-warn-soft">
            {t("installation.test")}
          </p>
        )}
        {!loading && (
          <header
            className={`flex items-center gap-3 px-4 py-2 ${user ? "on-side bg-side text-side-on lg:hidden" : "flex-wrap"}`}
          >
            {user && (
              <button
                ref={openButton}
                type="button"
                className={`${iconButton} -ms-2`}
                aria-label={t("nav.open")}
                aria-expanded={open}
                aria-controls="side-menu"
                onClick={() => setOpen(true)}
              >
                <Icon path="M4 6h16M4 12h16M4 18h16" size={22} />
              </button>
            )}
            {user && (
              <span className="flex items-center gap-2">
                <Logo size={28} white />
                <BrandName name={t("app.name")} className="text-lg" />
              </span>
            )}
            {!user && (
              <div className="ms-auto flex flex-wrap items-center gap-3">
                <LanguageSwitcher />
                <ThemeToggle />
              </div>
            )}
          </header>
        )}
        </div>
        {logoutFailed && (
          <p role="alert" className="bg-bad-soft px-4 py-2 text-center text-on-bad-soft">
            {t("auth.logoutFailed")}
          </p>
        )}
        <main ref={main} id="main" tabIndex={-1} className="mx-auto max-w-[100rem] p-4 outline-none print:max-w-none print:p-0">
          {user && current && current.pages.length > 1 && (
            <PageTabs label={t(current.label)} pages={current.pages} />
          )}
          <Outlet />
        </main>
        {user && password && <OwnPassword user={user} onClose={() => setPassword(false)} />}
        {user && about && <About onClose={() => setAbout(false)} />}
        {!loading && !user && (
          <footer className="px-4 pb-6 text-center print:hidden">
            <LegalLinks />
          </footer>
        )}
      </div>
    </div>
  );
}

/** An entry of the whole menu on a small screen: its pages are under it. */
function FullEntry({
  entry,
  here,
  pathname,
  onChoose,
}: {
  entry: MenuEntry;
  here: boolean;
  pathname: string;
  onChoose: () => void;
}) {
  const { t } = useTranslation();
  const row = "flex min-h-11 items-center gap-2.5 rounded-md px-2.5";
  const link = (to: string, children: ReactNode, chosen: boolean, under = false) => (
    <Link
      key={to}
      to={to}
      aria-current={chosen ? "page" : undefined}
      onClick={onChoose}
      className={`${row} ${under ? "ps-9.5" : ""} ${chosen ? "bg-side-sel font-semibold text-side-on" : "hover:text-side-on"}`}
    >
      {children}
    </Link>
  );
  const title = (
    <>
      <Icon path={entry.icon} />
      {t(entry.label)}
    </>
  );
  if (entry.pages.length === 1) return link(entry.pages[0].to, title, here);
  return (
    <div role="group" aria-label={t(entry.label)}>
      <span aria-hidden="true" className={`${row} text-side-on`}>
        {title}
      </span>
      {entry.pages.map((page) => link(page.to, t(page.label), page.to === pathname, true))}
    </div>
  );
}

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Outlet, useNavigate } from "react-router";

import type { Role } from "../api/client";
import { useAuth } from "../auth";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { ThemeToggle } from "./ThemeToggle";

/** Menu entries; each is shown only to roles that may use it. */
const NAV: { to: string; label: string; role: Role }[] = [
  { to: "/", label: "nav.dashboard", role: "operator" },
  { to: "/extensions", label: "nav.extensions", role: "operator" },
  { to: "/phones", label: "nav.phones", role: "operator" },
  { to: "/trunks", label: "nav.trunks", role: "operator" },
  { to: "/routes", label: "nav.routes", role: "operator" },
  { to: "/menus", label: "nav.menus", role: "operator" },
  { to: "/ring-groups", label: "nav.ringGroups", role: "operator" },
  { to: "/queues", label: "nav.queues", role: "operator" },
  { to: "/voicemail", label: "nav.voicemail", role: "operator" },
  { to: "/sounds", label: "nav.sounds", role: "operator" },
  { to: "/hours", label: "nav.hours", role: "operator" },
  { to: "/calls", label: "nav.calls", role: "operator" },
  { to: "/system", label: "nav.system", role: "admin" },
];

export function Layout() {
  const { t } = useTranslation();
  const { user, can, logout } = useAuth();
  const navigate = useNavigate();

  const [logoutFailed, setLogoutFailed] = useState(false);

  async function onLogout() {
    setLogoutFailed(false);
    try {
      await logout();
    } catch {
      setLogoutFailed(true);
      return;
    }
    navigate("/login", { replace: true });
  }

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="border-b border-line bg-panel">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 px-4 py-3">
          <span className="text-lg font-bold text-link">{t("app.name")}</span>
          {user && (
            <nav aria-label={t("nav.main")} className="flex flex-wrap gap-3 text-sm">
              {NAV.filter((item) => can(item.role)).map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end
                  className={({ isActive }) =>
                    isActive ? "font-semibold underline underline-offset-4" : "hover:underline"
                  }
                >
                  {t(item.label)}
                </NavLink>
              ))}
            </nav>
          )}
          <div className="ms-auto flex flex-wrap items-center gap-3">
            <LanguageSwitcher />
            <ThemeToggle />
            {user && (
              <div className="flex items-center gap-2 text-sm">
                <span dir="ltr" data-testid="current-user">{user.username}</span>
                <span className="rounded bg-key px-2 py-0.5 text-xs">
                  {t(`role.${user.role}`)}
                </span>
                <button
                  type="button"
                  onClick={onLogout}
                  className="rounded-md border border-ctl px-2 py-1 hover:bg-key"
                >
                  {t("auth.logout")}
                </button>
              </div>
            )}
          </div>
        </div>
      </header>
      {logoutFailed && (
        <p role="alert" className="bg-bad-soft px-4 py-2 text-center text-on-bad-soft">
          {t("auth.logoutFailed")}
        </p>
      )}
      <main className="mx-auto max-w-6xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  );
}

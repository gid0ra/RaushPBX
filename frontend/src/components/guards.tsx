import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { useAuth } from "../auth";
import { FirstPasswordPage } from "../pages/FirstPasswordPage";
import { NoAccessPage } from "../pages/NoAccessPage";
import { menuFor } from "../menu";
import { PAGE_PERMISSION, type PagePath } from "../permissions";
import { Spinner } from "./Spinner";

/** Only for signed-in users who may see this page; others sign in first and come back afterwards. */
export function RequireAuth({ page, children }: { page: PagePath; children: ReactNode }) {
  const { user, loading, signedOut, can } = useAuth();
  const location = useLocation();
  if (loading) return <Spinner />;
  if (!user && signedOut) return <Navigate to="/login" replace />;
  if (!user) {
    const next = location.pathname + location.search;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  if (user.must_change_password) return <FirstPasswordPage user={user} />;
  if (can(PAGE_PERMISSION[page])) return children;
  // Without the dashboard the panel begins with the first page this user may open.
  const first = menuFor((to) => can(PAGE_PERMISSION[to]))[0]?.entries[0].pages[0].to;
  return page === "/" && first ? <Navigate to={first} replace /> : <NoAccessPage />;
}

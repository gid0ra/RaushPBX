import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { useAuth } from "../auth";
import { NoAccessPage } from "../pages/NoAccessPage";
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
  return can(PAGE_PERMISSION[page]) ? children : <NoAccessPage />;
}

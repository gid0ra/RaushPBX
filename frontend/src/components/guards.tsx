import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import type { Role } from "../api/client";
import { useAuth } from "../auth";
import { NoAccessPage } from "../pages/NoAccessPage";
import { Spinner } from "./Spinner";

/** Only for signed-in users; others go to /login and come back afterwards. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading, signedOut } = useAuth();
  const location = useLocation();
  if (loading) return <Spinner />;
  if (!user && signedOut) return <Navigate to="/login" replace />;
  if (!user) {
    const next = location.pathname + location.search;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  return children;
}

/** Only for users with this role (admin passes every check). */
export function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { can } = useAuth();
  return can(role) ? children : <NoAccessPage />;
}

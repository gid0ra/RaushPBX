import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";

import { ApiError, apiGet, apiPost, apiPut, type Me, setForbiddenHandler, setUnauthorizedHandler } from "./api/client";
import { NAMES_KEY } from "./api/names";
import { setPbxZone } from "./format";
import type { Permission } from "./permissions";

type AuthState = {
  user: Me | null;
  loading: boolean;
  /** True after the server ended the session (expired or logged out elsewhere). */
  expired: boolean;
  /** True right after the user signed out here (no return address is kept). */
  signedOut: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  /** The user's own; every other session of the user ends. */
  changePassword: (current: string, next: string) => Promise<void>;
  /** For showing or hiding only; the API checks every request itself. */
  can: (permission: Permission) => boolean;
};

const AuthContext = createContext<AuthState | null>(null);

export const ME_KEY = ["auth", "me"];

/** Drop every cached answer except the signed-in user (clear() would detach its observer). */
function forgetData(queryClient: QueryClient, me: Me | null): void {
  queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
  queryClient.setQueryData(ME_KEY, me);
}

async function fetchMe(): Promise<Me | null> {
  try {
    const me = await apiGet<Me>("/auth/me");
    setPbxZone(me.timezone);
    return me;
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null;
    throw e;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [expired, setExpired] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const { data, isPending } = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000 });
  const user = data ?? null;
  const changing = useRef(false);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      // A request that was on its way with the token from before the change.
      if (changing.current) return;
      if (queryClient.getQueryData(ME_KEY)) setExpired(true);
      queryClient.setQueryData(ME_KEY, null);
    });
    setForbiddenHandler(() => void queryClient.invalidateQueries({ queryKey: ME_KEY }));
    return () => {
      setUnauthorizedHandler(null);
      setForbiddenHandler(null);
    };
  }, [queryClient]);

  // Any change may be one of a name that another page shows.
  useEffect(
    () =>
      queryClient.getMutationCache().subscribe((event) => {
        if (event.type === "updated" && event.action.type === "success")
          void queryClient.invalidateQueries({ queryKey: NAMES_KEY });
      }),
    [queryClient],
  );

  const login = useCallback(
    async (username: string, password: string) => {
      const me = await apiPost<Me>("/auth/login", { username, password });
      setPbxZone(me.timezone);
      setExpired(false);
      setSignedOut(false);
      forgetData(queryClient, me);
    },
    [queryClient],
  );

  /**
   * Ends the session on the server first. Local state is cleared only when the server
   * confirmed it (or the session was already gone); any other failure is thrown, so the
   * user is not told they are signed out while the session is still valid.
   */
  const logout = useCallback(async () => {
    try {
      await apiPost("/auth/logout");
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) throw e;
    }
    setExpired(false);
    setSignedOut(true);
    forgetData(queryClient, null);
  }, [queryClient]);

  const changePassword = useCallback(
    async (current: string, next: string) => {
      changing.current = true;
      try {
        await apiPut("/auth/password", { current, new: next });
      } finally {
        // Ends the panel's session if it is really over.
        await queryClient.fetchQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 0 }).catch(() => undefined);
        changing.current = false;
      }
    },
    [queryClient],
  );

  const can = useCallback((permission: Permission) => !!user?.permissions.includes(permission), [user]);

  return (
    <AuthContext.Provider value={{ user, loading: isPending, expired, signedOut, login, logout, changePassword, can }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}

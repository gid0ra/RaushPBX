import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { ApiError, apiGet, apiPost, type Me, type Role, setUnauthorizedHandler } from "./api/client";

type AuthState = {
  user: Me | null;
  loading: boolean;
  /** True after the server ended the session (expired or logged out elsewhere). */
  expired: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (role: Role) => boolean;
};

const AuthContext = createContext<AuthState | null>(null);

const ME_KEY = ["auth", "me"];

/** Drop every cached answer except the signed-in user (clear() would detach its observer). */
function forgetData(queryClient: QueryClient, me: Me | null): void {
  queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
  queryClient.setQueryData(ME_KEY, me);
}

async function fetchMe(): Promise<Me | null> {
  try {
    return await apiGet<Me>("/auth/me");
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null;
    throw e;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [expired, setExpired] = useState(false);
  const { data, isPending } = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000 });
  const user = data ?? null;

  useEffect(() => {
    setUnauthorizedHandler(() => {
      if (queryClient.getQueryData(ME_KEY)) setExpired(true);
      queryClient.setQueryData(ME_KEY, null);
    });
    return () => setUnauthorizedHandler(null);
  }, [queryClient]);

  const login = useCallback(
    async (username: string, password: string) => {
      const me = await apiPost<Me>("/auth/login", { username, password });
      setExpired(false);
      forgetData(queryClient, me);
    },
    [queryClient],
  );

  const logout = useCallback(async () => {
    try {
      await apiPost("/auth/logout");
    } finally {
      setExpired(false);
      forgetData(queryClient, null);
    }
  }, [queryClient]);

  // admin may do everything; operator only what is open to operators.
  const can = useCallback(
    (role: Role) => !!user && (user.role === "admin" || user.role === role),
    [user],
  );

  return (
    <AuthContext.Provider value={{ user, loading: isPending, expired, login, logout, can }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}

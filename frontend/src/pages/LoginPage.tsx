import { useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useNavigate, useSearchParams } from "react-router";

import { errorKey } from "../api/client";
import { SETUP_KEY, setupApi } from "../api/setup";
import { useAuth } from "../auth";
import { useDeviceLanguage } from "../i18n";
import { safeNext } from "../safeNext";

const LOGIN_ERRORS = ["auth.invalid_credentials", "auth.too_many_attempts"] as const;


export function LoginPage() {
  const { t } = useTranslation();
  const { user, login, expired } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [touched, setTouched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // An error here does not matter: signing in shows it.
  const setup = useQuery({ queryKey: SETUP_KEY, queryFn: setupApi.state, staleTime: Infinity, retry: false });
  useDeviceLanguage(setup.data?.language);

  if (user) return <Navigate to={next} replace />;
  if (setup.data?.needed) return <Navigate to="/setup" replace />;

  const missingUser = touched && !username.trim();
  const missingPassword = touched && !password;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    setError(null);
    if (!username.trim() || !password) return;
    setBusy(true);
    try {
      await login(username.trim(), password);
      navigate(next, { replace: true });
    } catch (err) {
      setError(errorKey(err, LOGIN_ERRORS));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  const input =
    "mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 dark:border-slate-600 dark:bg-slate-900";

  return (
    <section className="mx-auto max-w-sm">
      <h1 className="mb-6 text-2xl font-bold">{t("login.title")}</h1>
      {expired && !error && (
        <p role="status" className="mb-4 rounded-md bg-amber-100 p-3 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100">
          {t("login.expired")}
        </p>
      )}
      {error && (
        <p role="alert" className="mb-4 rounded-md bg-red-100 p-3 text-red-900 dark:bg-red-900/40 dark:text-red-100">
          {t(error)}
        </p>
      )}
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <div>
          <label htmlFor="login-username" className="text-sm font-medium">
            {t("login.username")}
          </label>
          <input
            id="login-username"
            className={input}
            name="username"
            autoComplete="username"
            autoFocus
            dir="ltr"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            aria-invalid={missingUser}
            aria-describedby={missingUser ? "username-error" : undefined}
          />
          {missingUser && (
            <span id="username-error" className="text-sm text-red-700 dark:text-red-400">
              {t("login.usernameRequired")}
            </span>
          )}
        </div>
        <div>
          <label htmlFor="login-password" className="text-sm font-medium">
            {t("login.password")}
          </label>
          <input
            id="login-password"
            className={input}
            type="password"
            name="password"
            autoComplete="current-password"
            dir="ltr"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-invalid={missingPassword}
            aria-describedby={missingPassword ? "password-error" : undefined}
          />
          {missingPassword && (
            <span id="password-error" className="text-sm text-red-700 dark:text-red-400">
              {t("login.passwordRequired")}
            </span>
          )}
        </div>
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-md bg-teal-700 px-4 py-2 font-semibold text-white hover:bg-teal-800 disabled:opacity-60"
        >
          {busy ? t("login.signingIn") : t("login.submit")}
        </button>
      </form>
    </section>
  );
}

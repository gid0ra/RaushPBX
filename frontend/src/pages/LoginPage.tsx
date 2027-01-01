import { useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useNavigate, useSearchParams } from "react-router";

import { errorKey } from "../api/client";
import { installationApi, PUBLIC_INSTALLATION_KEY } from "../api/installation";
import { SETUP_KEY, setupApi } from "../api/setup";
import { useAuth } from "../auth";
import { useDeviceLanguage } from "../i18n";
import { safeNext } from "../safeNext";
import { card, note } from "../components/Form";
import { btn, inputClass } from "../components/Dialog";
import { BrandHead } from "../components/Logo";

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
  const installation = useQuery({
    queryKey: PUBLIC_INSTALLATION_KEY,
    queryFn: installationApi.public,
    staleTime: Infinity,
    retry: false,
  }).data;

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

  return (
    <section className={`${card} mx-auto mt-4 max-w-md p-6 sm:mt-16 sm:p-8`}>
      <BrandHead name={t("app.name")} />
      <h1 className="text-xl font-bold">{t("login.title")}</h1>
      <p className="mb-6 text-ink2">
        <bdi className="wrap-anywhere">{installation?.name}</bdi>
      </p>
      {expired && !error && (
        <p role="status" className={`${note.warn} mb-4`}>
          {t("login.expired")}
        </p>
      )}
      {error && (
        <p role="alert" className={`${note.bad} mb-4`}>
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
            className={inputClass}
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
            <span id="username-error" className="text-sm text-bad">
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
            className={inputClass}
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
            <span id="password-error" className="text-sm text-bad">
              {t("login.passwordRequired")}
            </span>
          )}
        </div>
        <button
          type="submit"
          disabled={busy}
          className={`${btn.primary} w-full`}
        >
          {busy ? t("login.signingIn") : t("login.submit")}
        </button>
      </form>
    </section>
  );
}

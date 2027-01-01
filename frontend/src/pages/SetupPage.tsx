import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Navigate } from "react-router";

import { firstVoice, PROMPTS_ERRORS } from "../api/prompts";
import { SETUP_KEY, setupApi } from "../api/setup";
import { btn, inputClass } from "../components/Dialog";
import { card, describedBy, ErrorAlert, Field, note } from "../components/Form";
import { BrandHead } from "../components/Logo";
import { Spinner } from "../components/Spinner";
import { VoicePicker } from "../components/VoicePicker";
import { LANGUAGES } from "../i18n";
import { contains, NETWORKS_ERRORS, splitSubnets } from "./NetworksSettings";
import { SetupRestore } from "./SetupRestore";

const ERRORS = [
  ...NETWORKS_ERRORS,
  "setup.done",
  "setup.wrong_code",
  "setup.invalid_username",
  "setup.password_too_short",
  "settings.invalid_timezone",
  "auth.too_many_attempts",
  ...PROMPTS_ERRORS,
] as const;
const STEPS = ["code", "voice", "admin", "networks", "time", "updates"] as const;
const USERNAME = /^[a-z0-9][a-z0-9._-]{2,63}$/;
const MIN_PASSWORD = 12;
const BOX = `${card} mx-auto max-w-xl space-y-4 p-6 sm:mt-8 sm:p-8`;

/** First start of a new device. Nothing is stored before the last step. */
export function SetupPage() {
  const state = useQuery({ queryKey: SETUP_KEY, queryFn: setupApi.state, staleTime: Infinity });
  if (state.isPending) return <Spinner />;
  if (!state.data?.needed) return <Navigate to="/login" replace />;
  return <Wizard />;
}

function Wizard() {
  const { t, i18n } = useTranslation();
  const [step, setStep] = useState(0);
  const [restore, setRestore] = useState(false);
  const [touched, setTouched] = useState(false);
  const [code, setCode] = useState("");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [phone, setPhone] = useState("");
  const [management, setManagement] = useState("");
  const [timezone, setTimezone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone);
  /** null: the voice that goes with the language of the panel, until another one is picked. */
  const [picked, setPicked] = useState<string | null>(null);
  const [updates, setUpdates] = useState<boolean | null>(null);

  const check = useMutation({
    mutationFn: () => setupApi.check(code),
    onSuccess: (found) => {
      setPhone(found.phone.join("\n"));
      setManagement(found.management.join("\n"));
      go(1);
    },
  });
  const voices = useQuery({ queryKey: [...SETUP_KEY, "voices"], queryFn: setupApi.voices, staleTime: Infinity });
  const own = firstVoice(voices.data ?? [], i18n.language);
  const voice = picked ?? (own ?? firstVoice(voices.data ?? [], "en"))?.id ?? null;
  // The question about updates only where the server can look for them.
  const steps = STEPS.filter((s) => s !== "updates" || check.data?.can_check_updates);
  const name = steps[step];
  const last = step > 0 && step === steps.length - 1;
  const finish = useMutation({
    mutationFn: () =>
      setupApi.finish({
        code,
        language: i18n.language,
        username: username.trim().toLowerCase(),
        password,
        phone: splitSubnets(phone),
        management: splitSubnets(management),
        timezone: timezone.trim(),
        voice,
        update_check: updates,
      }),
  });

  function go(next: number) {
    finish.reset();
    setTouched(false);
    setStep(next);
  }

  const problems: Record<string, string | undefined> = {
    code: code.trim() ? undefined : "setup.codeRequired",
    username: USERNAME.test(username.trim().toLowerCase()) ? undefined : "errors.setup.invalid_username",
    password: password.length >= MIN_PASSWORD ? undefined : "errors.setup.password_too_short",
    again: again === password ? undefined : "setup.passwordsDiffer",
    phone: splitSubnets(phone).length ? undefined : "errors.network.empty",
    management: splitSubnets(management).length ? undefined : "errors.network.empty",
    timezone: timezone.trim() ? undefined : "errors.settings.invalid_timezone",
    updates: updates === null ? "setup.updates.required" : undefined,
  };
  const fields = { code: ["code"], voice: [], admin: ["username", "password", "again"], networks: ["phone", "management"], time: ["timezone"], updates: ["updates"] };
  const errorOf = (field: string) => (touched ? problems[field] : undefined);
  const ariaOf = (field: string, help = false) => describedBy(`setup-${field}`, errorOf(field), help);
  const aria = {
    code: ariaOf("code", true),
    username: ariaOf("username"),
    password: ariaOf("password", true),
    again: ariaOf("again"),
    phone: ariaOf("phone", true),
    management: ariaOf("management", true),
    timezone: ariaOf("timezone", true),
  };

  const mine = check.data?.your_address;
  const lockout = !!mine && splitSubnets(management).length > 0 && !contains(splitSubnets(management), mine);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (fields[name].some((f) => problems[f]) || (name === "networks" && lockout)) return;
    if (name === "code") check.mutate();
    else if (last) finish.mutate();
    else go(step + 1);
  }

  if (finish.isSuccess)
    return (
      <section className={BOX}>
        <BrandHead name={t("app.name")} />
        <h1 className="text-xl font-bold">{t("setup.doneTitle")}</h1>
        <p role="status">{t("setup.doneText", { username: username.trim().toLowerCase() })}</p>
        {/* A full page load: the certificate may be a new one now. */}
        <a href="/login" className={`inline-block ${btn.primary}`}>
          {t("login.submit")}
        </a>
      </section>
    );

  if (restore)
    return (
      <section className={BOX}>
        <BrandHead name={t("app.name")} />
        <h1 className="text-xl font-bold">{t("setup.restore.title")}</h1>
        <SetupRestore code={code} onBack={() => setRestore(false)} />
      </section>
    );

  const languageField = (
    <Field id="setup-language" label={t("language.label")}>
      <select
        id="setup-language"
        className={inputClass}
        value={i18n.language}
        onChange={(e) => void i18n.changeLanguage(e.target.value)}
      >
        {LANGUAGES.map((l) => (
          <option key={l.code} value={l.code} lang={l.code}>
            {t(`language.${l.code}`)}
          </option>
        ))}
      </select>
    </Field>
  );

  const busy = check.isPending || finish.isPending;
  return (
    <section className={BOX}>
      <BrandHead name={t("app.name")} />
      <h1 className="text-xl font-bold">{t("setup.title")}</h1>
      <p className="text-sm text-ink2">
        {t("setup.step", {
          n: (step + 1).toLocaleString(i18n.language),
          of: steps.length.toLocaleString(i18n.language),
        })}
        {": "}
        {t(`setup.steps.${name}`)}
      </p>
      <div aria-hidden="true" className="flex gap-1.5">
        {steps.map((s, i) => (
          <span key={s} className={`h-1 flex-1 rounded-full ${i <= step ? "bg-accent" : "bg-line"}`} />
        ))}
      </div>
      {check.isError && name === "code" && <ErrorAlert error={check.error} known={ERRORS} />}
      {finish.isError && <ErrorAlert error={finish.error} known={ERRORS} />}
      <form key={name} onSubmit={onSubmit} noValidate className="space-y-4">
        {name === "code" && (
          <>
            {languageField}
            <Field id="setup-code" label={t("setup.code")} error={errorOf("code")} help={t("setup.codeHelp")}>
              <input
                id="setup-code"
                className={`${inputClass} uppercase tracking-widest`}
                dir="ltr"
                autoComplete="off"
                spellCheck={false}
                placeholder="XXXX-XXXX"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                {...aria.code}
              />
            </Field>
          </>
        )}
        {name === "voice" && (
          <>
            <p className="text-sm">
              {t("setup.restore.offer")}{" "}
              <button type="button" className="font-semibold underline" onClick={() => setRestore(true)}>
                {t("setup.restore.title")}
              </button>
            </p>
            {languageField}
            {voices.data && voice ? (
              <>
                {!own && <p className={`${note.info} text-sm`}>{t("setup.voice.noOwn")}</p>}
                <VoicePicker
                  id="setup-voice"
                  voices={voices.data}
                  value={voice}
                  onChange={setPicked}
                  sampleUrl={setupApi.sampleUrl}
                />
                <p className="text-sm text-ink2">{t("setup.voice.later")}</p>
              </>
            ) : (
              <p className="text-sm">{t(voices.isPending ? "common.loading" : "setup.voice.failed")}</p>
            )}
          </>
        )}
        {name === "admin" && (
          <>
            <Field id="setup-username" label={t("login.username")} error={errorOf("username")}>
              <input
                id="setup-username"
                className={inputClass}
                dir="ltr"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                {...aria.username}
              />
            </Field>
            <Field
              id="setup-password"
              label={t("login.password")}
              error={errorOf("password")}
              help={t("setup.passwordHelp")}
            >
              <input
                id="setup-password"
                type="password"
                className={inputClass}
                dir="ltr"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                {...aria.password}
              />
            </Field>
            <Field id="setup-again" label={t("setup.passwordAgain")} error={errorOf("again")}>
              <input
                id="setup-again"
                type="password"
                className={inputClass}
                dir="ltr"
                autoComplete="new-password"
                value={again}
                onChange={(e) => setAgain(e.target.value)}
                {...aria.again}
              />
            </Field>
          </>
        )}
        {name === "networks" && (
          <>
            <p className="text-sm text-ink2">{t("system.networks.intro")}</p>
            <p className={`${note.info} text-sm`}>
              {t("setup.fixedAddress")}
            </p>
            <Field
              id="setup-phone"
              label={t("system.networks.phone")}
              error={errorOf("phone")}
              help={t("system.networks.phoneHelp")}
            >
              <textarea
                id="setup-phone"
                className={inputClass}
                dir="ltr"
                rows={3}
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                {...aria.phone}
              />
            </Field>
            <Field
              id="setup-management"
              label={t("system.networks.management")}
              error={errorOf("management")}
              help={t("setup.managementHelp")}
            >
              <textarea
                id="setup-management"
                className={inputClass}
                dir="ltr"
                rows={3}
                value={management}
                onChange={(e) => setManagement(e.target.value)}
                {...aria.management}
              />
            </Field>
            {mine && !lockout && <p className="text-sm">{t("system.networks.yourAddress", { address: mine })}</p>}
            {lockout && (
              <p
                role="alert"
                data-testid="setup-lockout"
                className={`${note.warn} text-sm`}
              >
                {t("setup.lockout", { address: mine })}
              </p>
            )}
          </>
        )}
        {name === "time" && (
          <Field
            id="setup-timezone"
            label={t("hours.timezone")}
            error={errorOf("timezone")}
            help={t("hours.timezoneHelp")}
          >
            <input
              id="setup-timezone"
              className={inputClass}
              dir="ltr"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              {...aria.timezone}
            />
          </Field>
        )}
        {name === "updates" && (
          <fieldset className="space-y-3" aria-describedby="setup-updates-error">
            <legend className="font-semibold">{t("setup.updates.question")}</legend>
            <p className="text-sm">{t("system.update.auto.explain")}</p>
            {([true, false] as const).map((answer) => (
              <label key={String(answer)} className="flex min-h-11 items-center gap-2">
                <input
                  type="radio"
                  name="setup-updates"
                  checked={updates === answer}
                  onChange={() => setUpdates(answer)}
                />
                {t(answer ? "setup.updates.yes" : "setup.updates.no")}
              </label>
            ))}
            {touched && updates === null && (
              <p id="setup-updates-error" role="alert" className="text-sm text-bad">
                {t("setup.updates.required")}
              </p>
            )}
            <p className="text-sm text-ink2">{t("setup.updates.later")}</p>
          </fieldset>
        )}
        <div className="flex justify-between gap-2">
          {step > 0 ? (
            <button type="button" className={btn.secondary} disabled={busy} onClick={() => go(step - 1)}>
              {t("setup.back")}
            </button>
          ) : (
            <span />
          )}
          <button type="submit" className={btn.primary} disabled={busy}>
            {busy ? t("common.saving") : t(last ? "setup.finish" : "common.next")}
          </button>
        </div>
      </form>
    </section>
  );
}

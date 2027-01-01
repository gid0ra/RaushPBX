import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type Phone,
  PHONE_ERRORS,
  phonesApi,
  type RevealedWebPassword,
  validWebPassword,
  type Vendor,
  WEB_PASSWORD_VENDORS,
  type WebPasswordState,
} from "../../api/phones";
import { useAuth } from "../../auth";
import { btn, inputClass } from "../../components/Dialog";
import { card, describedBy, ErrorAlert, Field, note } from "../../components/Form";
import { FormGroup } from "../../components/FormPanel";
import { SecretView } from "../../components/SecretView";
import { formatTime } from "../../format";

/** Grandstream phones ask for their file at every start (P238); nothing else is needed. */
const byRestart = (vendor: Vendor) => (vendor === "grandstream" ? "Restart" : "");

/** What RaushPBX knows about the password of a phone's web page. It knows that the phone fetched
 * its file, never that the phone took the password, so it does not say so. */
export function WebPasswordStatus({ state, vendor }: { state: WebPasswordState; vendor: Vendor }) {
  const { t, i18n } = useTranslation();
  if (!state.source)
    return <p className="text-sm">{t(state.earlier ? "phones.web.earlier" : "phones.web.untouched")}</p>;
  const time = state.set_at
    ? formatTime(state.set_at, i18n.language, { dateStyle: "short", timeStyle: "short" })
    : "";
  return (
    <div className="space-y-1 text-sm">
      <p>{t(state.source === "phone" ? "phones.web.own" : "phones.web.default")}</p>
      <p data-testid="web-password-fetched" className={state.fetched ? undefined : "text-warn"}>
        {t(state.fetched ? "phones.web.fetched" : `phones.web.notFetched${byRestart(vendor)}`, { time })}
      </p>
    </div>
  );
}

function Reveal({ load, label }: { load: () => Promise<RevealedWebPassword>; label: string }) {
  const { t } = useTranslation();
  const reveal = useMutation({ mutationFn: load, gcTime: 0 });
  if (reveal.data)
    return (
      <div className="space-y-1">
        <p className="text-sm">{t("phones.web.username", { username: reveal.data.username })}</p>
        <SecretView password={reveal.data.password} />
      </div>
    );
  return (
    <>
      {reveal.isError && <ErrorAlert error={reveal.error} known={PHONE_ERRORS} />}
      <button type="button" className={btn.small} disabled={reveal.isPending} onClick={() => reveal.mutate()}>
        {label}
      </button>
    </>
  );
}

function PasswordInput({
  id,
  label,
  help,
  error,
  value,
  onChange,
}: {
  id: string;
  label: string;
  help: string;
  error?: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const generate = useMutation({
    mutationFn: phonesApi.generateWebPassword,
    onSuccess: (data) => onChange(data.password),
    gcTime: 0,
  });
  return (
    <>
      {generate.isError && <ErrorAlert error={generate.error} known={PHONE_ERRORS} />}
      <Field id={id} label={label} error={error} help={help}>
        <div className="flex items-center gap-2">
          <input
            id={id}
            className={`${inputClass} font-mono`}
            dir="ltr"
            autoComplete="off"
            spellCheck={false}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            {...describedBy(id, error, true)}
          />
          <button type="button" className={`${btn.small} whitespace-nowrap`} disabled={generate.isPending} onClick={() => generate.mutate()}>
            {t("phones.web.generate")}
          </button>
        </div>
      </Field>
    </>
  );
}

/** What the form sends: undefined = no change, "" = remove. */
export type WebPasswordChange = string | undefined;

/** Translation key of the error in the phone form, if any. */
export function webPasswordError(vendor: Vendor, change: WebPasswordChange): string | undefined {
  if (!change || validWebPassword(change, [vendor])) return undefined;
  return `phones.web.rule.${vendor}`;
}

/** The part of the phone form for the password of the phone's web page. */
export function WebPasswordSection({
  phone,
  vendor,
  change,
  onChange,
  error,
}: {
  phone?: Phone;
  vendor: Vendor;
  change: WebPasswordChange;
  onChange: (change: WebPasswordChange) => void;
  error?: string;
}) {
  const { t } = useTranslation();
  const { can } = useAuth();
  if (!WEB_PASSWORD_VENDORS.includes(vendor)) return null;
  const state = phone?.web_password;
  const removing = change === "";
  // A new phone has nothing to protect yet.
  if (phone && !can("phones.secrets"))
    return state ? (
      <FormGroup title={t("phones.web.title")}>
        <WebPasswordStatus state={state} vendor={vendor} />
      </FormGroup>
    ) : null;
  return (
    <FormGroup title={t("phones.web.title")}>
      {state && <WebPasswordStatus state={state} vendor={vendor} />}
      {phone && state?.source && (
        <Reveal load={() => phonesApi.webPassword(phone.mac)} label={t("phones.web.show")} />
      )}
      {removing ? (
        <div className={`${note.ask} space-y-2`}>
          <p>{t("phones.web.removeNote")}</p>
          <button type="button" className={btn.small} onClick={() => onChange(undefined)}>
            {t("phones.web.keep")}
          </button>
        </div>
      ) : (
        <>
          <PasswordInput
            id="phone-web-password"
            label={t(state?.source === "phone" ? "phones.web.new" : "phones.web.field")}
            help={`${t(`phones.web.rule.${vendor}`)} ${t(
              state?.source === "phone" ? "phones.web.emptyKeeps" : "phones.web.emptyUntouched",
            )}`}
            error={error}
            value={change ?? ""}
            onChange={(value) => onChange(value || undefined)}
          />
          {change && <p className="text-sm text-warn">{t(`phones.web.nextProvision${byRestart(vendor)}`)}</p>}
          {state?.source === "phone" && (
            <button type="button" className={btn.small} onClick={() => onChange("")}>
              {t("phones.web.remove")}
            </button>
          )}
        </>
      )}
    </FormGroup>
  );
}

const DEFAULT_KEY = ["settings", "phones"] as const;

/** Admin: the optional default password for the web pages of all phones. */
export function PhoneWebPasswordSettings() {
  const { t, i18n } = useTranslation();
  const canSet = useAuth().can("phones.secrets");
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: DEFAULT_KEY, queryFn: phonesApi.defaultWebPassword });
  const [password, setPassword] = useState("");
  const [touched, setTouched] = useState(false);
  const [confirmOff, setConfirmOff] = useState(false);
  const invalid = !validWebPassword(password, WEB_PASSWORD_VENDORS);
  const save = useMutation({
    mutationFn: (value: string | null) => phonesApi.setDefaultWebPassword(value),
    onSuccess: (data) => {
      queryClient.setQueryData(DEFAULT_KEY, data);
      void queryClient.invalidateQueries({ queryKey: ["phones"] });
      setPassword("");
      setTouched(false);
      setConfirmOff(false);
    },
  });
  if (!query.data) return null;
  const { enabled, set_at } = query.data;

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!invalid) save.mutate(password);
  }

  return (
    <form onSubmit={onSubmit} noValidate className={`${card} space-y-4 p-5`} data-testid="phone-web-default">
      <h2 className="text-lg font-semibold">{t("phones.web.defaultTitle")}</h2>
      <p className="text-sm text-ink2">{t("phones.web.defaultHelp")}</p>
      {save.isError && <ErrorAlert error={save.error} known={PHONE_ERRORS} />}
      <p role="status" className="text-sm font-medium">
        {enabled
          ? t("phones.web.defaultOn", {
              time: set_at
                ? formatTime(set_at, i18n.language, { dateStyle: "short", timeStyle: "short" })
                : "",
            })
          : t("phones.web.defaultOff")}
      </p>
      {enabled && canSet && <Reveal key={set_at} load={phonesApi.revealDefaultWebPassword} label={t("phones.web.show")} />}
      {canSet && (
        <PasswordInput
          id="phone-web-default"
          label={t(enabled ? "phones.web.new" : "phones.web.field")}
          help={t("phones.web.rule.all")}
          error={touched && invalid ? "phones.web.rule.all" : undefined}
          value={password}
          onChange={setPassword}
        />
      )}
      {confirmOff ? (
        <div className={`${note.ask} space-y-2`}>
          <p>{t("phones.web.offConfirm")}</p>
          <div className="flex gap-2">
            <button type="button" className={btn.danger} disabled={save.isPending} onClick={() => save.mutate(null)}>
              {t("phones.web.off")}
            </button>
            <button type="button" className={btn.secondary} onClick={() => setConfirmOff(false)}>
              {t("common.cancel")}
            </button>
          </div>
        </div>
      ) : (
        <div className="flex justify-end gap-2">
          {enabled && (
            <button type="button" className={btn.secondary} onClick={() => setConfirmOff(true)}>
              {t("phones.web.off")}
            </button>
          )}
          {canSet && (
            <button type="submit" disabled={save.isPending} className={btn.primary}>
              {save.isPending ? t("common.saving") : t("common.save")}
            </button>
          )}
        </div>
      )}
    </form>
  );
}

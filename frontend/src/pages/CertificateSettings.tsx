import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { CA_URL, type Certificate, CERTIFICATE_KEY, certificateApi } from "../api/certificate";
import { btn, Dialog, inputClass } from "../components/Dialog";
import { ErrorAlert, Field, Ltr } from "../components/Form";

const ERRORS = [
  "certificate.https_off",
  "certificate.invalid",
  "certificate.invalid_key",
  "certificate.key_encrypted",
  "certificate.key_mismatch",
  "certificate.missing",
  "certificate.no_names",
  "certificate.not_valid_now",
  "auth.forbidden",
] as const;
const CERTIFICATE_ID = "own-certificate";
const KEY_ID = "own-key";
const MONO = `${inputClass} font-mono text-xs`;

/** Admin: the certificate the panel shows on the LAN. */
export function CertificateSettings() {
  const { t } = useTranslation();
  const { data } = useQuery({ queryKey: CERTIFICATE_KEY, queryFn: certificateApi.get });
  if (!data) return null;
  return (
    <div
      data-testid="certificate"
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800"
    >
      <h2 className="text-lg font-semibold">{t("system.certificate.title")}</h2>
      {data.https ? (
        <Details data={data} />
      ) : (
        <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.certificate.off")}</p>
      )}
    </div>
  );
}

function Details({ data }: { data: Certificate }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const received = (next: Certificate) => queryClient.setQueryData(CERTIFICATE_KEY, next);
  const newCa = useMutation({
    mutationFn: certificateApi.newCa,
    onSuccess: received,
    onSettled: () => setAsking(false),
  });
  const removeOwn = useMutation({
    mutationFn: certificateApi.removeOwn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: CERTIFICATE_KEY }),
  });
  const words = {
    name: data.names.join(", "),
    device: data.device_name,
    addresses: data.device_addresses.join(", "),
  };

  return (
    <>
      {data.problems.map((problem) => (
        <p
          key={problem}
          role="alert"
          className="rounded-md bg-amber-100 p-3 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100"
        >
          {t(`system.certificate.problem.${problem}`, words)}
        </p>
      ))}
      {data.fingerprint && data.not_after && (
        <dl className="grid gap-3 sm:grid-cols-2">
          <dt className="text-slate-500">{t("system.certificate.kind")}</dt>
          <dd>{t(data.own ? "system.certificate.kindOwn" : "system.certificate.kindLocal")}</dd>
          <dt className="text-slate-500">{t("system.certificate.names")}</dt>
          <dd>
            {[...data.names, ...data.addresses].map((name) => (
              <Ltr key={name}>{name}</Ltr>
            ))}
          </dd>
          <dt className="text-slate-500">{t("system.certificate.validUntil")}</dt>
          <dd>{new Date(data.not_after).toLocaleDateString(i18n.language)}</dd>
          <dt className="text-slate-500">{t("system.certificate.fingerprint")}</dt>
          <dd>
            <Ltr className="font-mono text-xs break-all">{data.fingerprint}</Ltr>
          </dd>
          {data.ca_fingerprint && (
            <>
              <dt className="text-slate-500">{t("system.certificate.caFingerprint")}</dt>
              <dd>
                <Ltr className="font-mono text-xs break-all">{data.ca_fingerprint}</Ltr>
              </dd>
            </>
          )}
        </dl>
      )}
      {newCa.isError && <ErrorAlert error={newCa.error} known={ERRORS} />}
      {removeOwn.isError && <ErrorAlert error={removeOwn.error} known={ERRORS} />}
      {data.own ? (
        <button
          type="button"
          className={btn.secondary}
          disabled={removeOwn.isPending}
          onClick={() => removeOwn.mutate()}
        >
          {t("system.certificate.backToLocal")}
        </button>
      ) : (
        <>
          <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.certificate.downloadHelp")}</p>
          <div className="flex flex-wrap gap-2">
            <a href={CA_URL} download className={btn.secondary}>
              {t("system.certificate.downloadCa")}
            </a>
            <button type="button" className={btn.secondary} onClick={() => setAsking(true)}>
              {t("system.certificate.newCa")}
            </button>
          </div>
        </>
      )}
      <OwnForm onSaved={received} />
      {asking && (
        <Dialog
          title={t("system.certificate.newCa")}
          onClose={() => setAsking(false)}
          footer={
            <>
              <button type="button" className={btn.secondary} onClick={() => setAsking(false)}>
                {t("common.cancel")}
              </button>
              <button
                type="button"
                className={btn.danger}
                disabled={newCa.isPending}
                onClick={() => newCa.mutate()}
              >
                {t("system.certificate.newCa")}
              </button>
            </>
          }
        >
          <p>{t("system.certificate.newCaConfirm")}</p>
        </Dialog>
      )}
    </>
  );
}

function OwnForm({ onSaved }: { onSaved: (next: Certificate) => void }) {
  const { t } = useTranslation();
  const [certificate, setCertificate] = useState("");
  const [key, setKey] = useState("");
  const [incomplete, setIncomplete] = useState(false);
  const save = useMutation({
    mutationFn: () => certificateApi.useOwn(certificate, key),
    onSuccess: (next) => {
      // The key must not stay on the screen.
      setCertificate("");
      setKey("");
      onSaved(next);
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const missing = !certificate.trim() || !key.trim();
    setIncomplete(missing);
    if (!missing) save.mutate();
  }

  return (
    <details>
      <summary className="cursor-pointer font-medium">{t("system.certificate.ownTitle")}</summary>
      <form onSubmit={onSubmit} noValidate className="mt-3 space-y-3">
        <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.certificate.ownHelp")}</p>
        {save.isError && <ErrorAlert error={save.error} known={ERRORS} />}
        <Field id={CERTIFICATE_ID} label={t("system.certificate.certificate")}>
          <textarea
            id={CERTIFICATE_ID}
            dir="ltr"
            rows={5}
            spellCheck={false}
            className={MONO}
            value={certificate}
            onChange={(e) => setCertificate(e.target.value)}
          />
        </Field>
        <Field
          id={KEY_ID}
          label={t("system.certificate.key")}
          error={incomplete ? "system.certificate.ownNeeded" : undefined}
        >
          <textarea
            id={KEY_ID}
            dir="ltr"
            rows={5}
            spellCheck={false}
            autoComplete="off"
            className={MONO}
            value={key}
            onChange={(e) => setKey(e.target.value)}
          />
        </Field>
        <button type="submit" className={btn.primary} disabled={save.isPending}>
          {save.isPending ? t("common.saving") : t("system.certificate.upload")}
        </button>
      </form>
    </details>
  );
}

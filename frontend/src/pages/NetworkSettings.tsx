import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { apiGet, apiPost, apiPut } from "../api/client";
import { btn, inputClass } from "../components/Dialog";
import { describedBy, ErrorAlert, Field } from "../components/Form";

type Network = { public_address: string | null };

export const NETWORK_ERRORS = ["network.invalid_address", "network.detect_failed", "auth.forbidden"] as const;

const IPV4 = /^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$/;

/** Client-side check that mirrors the API; the API stays the authority. */
export function validPublicAddress(value: string): boolean {
  const v = value.trim();
  return !v || (IPV4.test(v) && !/^(127\.|0\.|169\.254\.|22[4-9]\.|2[3-5]\d\.)/.test(v));
}

/** Admin: the public address announced to providers when the server is behind NAT. */
export function NetworkSettings() {
  const query = useQuery({ queryKey: ["settings", "network"], queryFn: () => apiGet<Network>("/settings/network") });
  if (!query.data) return null;
  return <NetworkForm initial={query.data.public_address ?? ""} />;
}

function NetworkForm({ initial }: { initial: string }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [address, setAddress] = useState(initial);
  const [touched, setTouched] = useState(false);
  const [saved, setSaved] = useState(false);
  const error = touched && !validPublicAddress(address) ? "system.network.invalid" : undefined;
  const aria = describedBy("network-address", error, true);

  const save = useMutation({
    mutationFn: () => apiPut<Network>("/settings/network", { public_address: address.trim() || null }),
    onSuccess: (data) => {
      queryClient.setQueryData(["settings", "network"], data);
      setAddress(data.public_address ?? "");
      setSaved(true);
    },
  });
  const detect = useMutation({
    mutationFn: () => apiPost<{ address: string }>("/settings/network/detect"),
    onSuccess: (data) => {
      setAddress(data.address);
      setSaved(false);
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    setSaved(false);
    if (validPublicAddress(address)) save.mutate();
  }

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800"
    >
      <h2 className="text-lg font-semibold">{t("system.network.title")}</h2>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.network.intro")}</p>
      {save.isError && <ErrorAlert error={save.error} known={NETWORK_ERRORS} />}
      {detect.isError && <ErrorAlert error={detect.error} known={NETWORK_ERRORS} />}
      {saved && (
        <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">
          {t("system.network.saved")}
        </p>
      )}
      <Field id="network-address" label={t("system.network.address")} error={error} help={t("system.network.help")}>
        <div className="flex flex-wrap gap-2">
          <input
            id="network-address"
            className={`${inputClass} max-w-xs`}
            dir="ltr"
            inputMode="decimal"
            value={address}
            onChange={(e) => {
              setAddress(e.target.value);
              setSaved(false);
            }}
            {...aria}
          />
          <button type="button" className={btn.secondary} onClick={() => detect.mutate()} disabled={detect.isPending}>
            {detect.isPending ? t("system.network.detecting") : t("system.network.detect")}
          </button>
        </div>
      </Field>
      <p className="text-sm text-amber-700 dark:text-amber-400">{t("system.network.warning")}</p>
      <div className="flex justify-end">
        <button type="submit" disabled={save.isPending} className={btn.primary}>
          {save.isPending ? t("common.saving") : t("common.save")}
        </button>
      </div>
    </form>
  );
}

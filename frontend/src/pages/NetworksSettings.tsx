import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { apiGet, apiPost, apiPut } from "../api/client";
import { btn, inputClass } from "../components/Dialog";
import { describedBy, ErrorAlert, Field, Ltr } from "../components/Form";

type Networks = {
  phone: string[];
  management: string[];
  pending: { id: string; management: string[]; seconds_left: number } | null;
  your_address: string | null;
  pbx_address: string | null;
};

export const NETWORKS_ERRORS = [
  "network.invalid_subnet",
  "network.ipv6_not_supported",
  "network.too_wide",
  "network.overlap",
  "network.empty",
  "network.too_many",
  "network.would_lock_out",
  "network.confirm_expired",
  "network.address_not_allowed",
  "auth.forbidden",
] as const;

const KEY = ["settings", "networks"];
const PATH = "/settings/networks";
const PHONE_ID = "networks-phone";
const MANAGEMENT_ID = "networks-management";

/** One subnet per line; commas and spaces separate too. */
export function splitSubnets(text: string): string[] {
  return text.split(/[\s,،]+/).filter(Boolean);
}

const toNumber = (ip: string) => ip.split(".").reduce((n, part) => n * 256 + Number(part), 0);

/** Whether an IPv4 address is in one of the subnets. The API decides; this only warns early. */
export function contains(subnets: string[], address: string): boolean {
  return subnets.some((subnet) => {
    const [network, prefix = "32"] = subnet.split("/");
    const size = 2 ** (32 - Number(prefix));
    return Math.floor(toNumber(network) / size) === Math.floor(toNumber(address) / size);
  });
}

/** Admin: the subnets phones and the panel may be used from. */
export function NetworksSettings() {
  const query = useQuery({ queryKey: KEY, queryFn: () => apiGet<Networks>(PATH) });
  if (!query.data) return null;
  return <NetworksForm data={query.data} receivedAt={query.dataUpdatedAt} />;
}

function NetworksForm({ data, receivedAt }: { data: Networks; receivedAt: number }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [phone, setPhone] = useState(data.phone.join("\n"));
  const [management, setManagement] = useState((data.pending?.management ?? data.management).join("\n"));
  const [submitted, setSubmitted] = useState(false);
  const [note, setNote] = useState<"saved" | "kept" | "reverted" | null>(null);
  const phoneError = submitted && !splitSubnets(phone).length ? "errors.network.empty" : undefined;
  const managementError = submitted && !splitSubnets(management).length ? "errors.network.empty" : undefined;

  const received = (next: Networks) => queryClient.setQueryData(KEY, next);
  const save = useMutation({
    mutationFn: () =>
      apiPut<Networks>(PATH, { phone: splitSubnets(phone), management: splitSubnets(management) }),
    onSuccess: (next) => {
      received(next);
      setPhone(next.phone.join("\n"));
      setManagement((next.pending?.management ?? next.management).join("\n"));
      setNote(next.pending ? null : "saved");
    },
  });

  function wentBack(next: Networks) {
    received(next);
    setManagement(next.management.join("\n"));
    setNote("reverted");
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitted(true);
    setNote(null);
    if (splitSubnets(phone).length && splitSubnets(management).length) save.mutate();
  }

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800"
    >
      <h2 className="text-lg font-semibold">{t("system.networks.title")}</h2>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t("system.networks.intro")}</p>
      {data.pending && (
        <PendingChange
          key={data.pending.id}
          pending={data.pending}
          deadline={receivedAt + data.pending.seconds_left * 1000}
          onKept={(next) => {
            received(next);
            setNote("kept");
          }}
          onReverted={wentBack}
        />
      )}
      {save.isError && <ErrorAlert error={save.error} known={NETWORKS_ERRORS} />}
      {note && (
        <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">
          {t(`system.networks.${note}`)}
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          id={PHONE_ID}
          label={t("system.networks.phone")}
          error={phoneError}
          help={t("system.networks.phoneHelp")}
        >
          <textarea
            id={PHONE_ID}
            className={inputClass}
            dir="ltr"
            rows={4}
            spellCheck={false}
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            {...describedBy(PHONE_ID, phoneError, true)}
          />
        </Field>
        <Field
          id={MANAGEMENT_ID}
          label={t("system.networks.management")}
          error={managementError}
          help={t("system.networks.managementHelp")}
        >
          <textarea
            id={MANAGEMENT_ID}
            className={inputClass}
            dir="ltr"
            rows={4}
            spellCheck={false}
            value={management}
            onChange={(e) => setManagement(e.target.value)}
            {...describedBy(MANAGEMENT_ID, managementError, true)}
          />
        </Field>
      </div>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        {data.your_address
          ? t("system.networks.yourAddress", { address: `\u2066${data.your_address}\u2069` })
          : t("system.networks.local")}
      </p>
      {!data.pbx_address && (
        <p className="text-sm text-amber-700 dark:text-amber-400">{t("system.networks.noPbxAddress")}</p>
      )}
      <p className="text-sm text-amber-700 dark:text-amber-400">{t("system.networks.warning")}</p>
      <div className="flex justify-end">
        <button type="submit" disabled={save.isPending} className={btn.primary}>
          {save.isPending ? t("common.saving") : t("common.save")}
        </button>
      </div>
    </form>
  );
}

/** The new management list is being tried: keep it before the time is over, or it goes back. */
function PendingChange({
  pending,
  deadline,
  onKept,
  onReverted,
}: {
  pending: NonNullable<Networks["pending"]>;
  deadline: number;
  onKept: (next: Networks) => void;
  onReverted: (next: Networks) => void;
}) {
  const { t } = useTranslation();
  const [now, setNow] = useState(() => Date.now());
  const left = Math.max(0, Math.ceil((deadline - now) / 1000));
  const over = left === 0;
  useEffect(() => {
    if (over) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [over]);

  const keep = useMutation({
    mutationFn: () => apiPost<Networks>(`${PATH}/confirm`, { id: pending.id }),
    onSuccess: onKept,
  });
  const revert = useMutation({ mutationFn: () => apiPost<Networks>(`${PATH}/revert`), onSuccess: onReverted });
  const busy = keep.isPending || revert.isPending;

  return (
    <div
      role="alert"
      className="space-y-3 rounded-md border border-amber-400 bg-amber-50 p-3 text-amber-950 dark:border-amber-600 dark:bg-amber-900/30 dark:text-amber-50"
    >
      <p className="font-semibold">{t("system.networks.pendingTitle")}</p>
      <Ltr>{pending.management.join(", ")}</Ltr>
      <p className="text-sm" aria-live="off">
        {over ? t("system.networks.pendingOver") : t("system.networks.pendingLeft", { count: left })}
      </p>
      {keep.isError && <ErrorAlert error={keep.error} known={NETWORKS_ERRORS} />}
      {revert.isError && <ErrorAlert error={revert.error} known={NETWORKS_ERRORS} />}
      <div className="flex flex-wrap gap-2">
        {!over && (
          <button type="button" className={btn.primary} disabled={busy} onClick={() => keep.mutate()}>
            {t("system.networks.keep")}
          </button>
        )}
        <button type="button" className={btn.secondary} disabled={busy} onClick={() => revert.mutate()}>
          {t(over ? "system.networks.showOld" : "system.networks.revert")}
        </button>
      </div>
    </div>
  );
}

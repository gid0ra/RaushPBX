import { useMutation, useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { apiGet, apiPost, errorKey } from "../api/client";
import { BackupSettings } from "./BackupSettings";
import { CallRecordSettings } from "./CallRecordSettings";
import { CertificateSettings } from "./CertificateSettings";
import { HostSettings } from "./HostSettings";
import { NetworkSettings } from "./NetworkSettings";
import { InstallationSettings } from "./InstallationSettings";
import { NetworksSettings } from "./NetworksSettings";
import { UpdateSettings } from "./UpdateSettings";
import { VoiceSettings } from "./VoiceSettings";
import { PhoneWebPasswordSettings } from "./phones/WebPassword";
import { card } from "../components/Form";
import { btn } from "../components/Dialog";
import { formatTime } from "../format";
import { PageHead } from "../components/PageHead";

type Status = {
  asterisk: {
    state: "up" | "down" | "unconfigured";
    version: string | null;
    started_at: string | null;
    last_reload_at: string | null;
  };
  extensions: { total: number; enabled: number; online: number | null };
};

type ApplyResult = { status: "applied" | "unchanged"; extensions: number };

const APPLY_ERRORS = [
  "asterisk.apply_busy",
  "asterisk.apply_failed",
  "asterisk.apply_rolled_back",
  "asterisk.not_configured",
] as const;

/** The System pages are for admins only. Each one is a tab. */
function Section({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <section className="space-y-6">
      <PageHead title={t("system.title")} />
      {children}
    </section>
  );
}

export const SystemUpdatePage = () => (
  <Section>
    <UpdateSettings />
  </Section>
);

/** Who may use the PBX, the address outside, and the certificate of the panel. */
export const SystemNetworkPage = () => (
  <Section>
    <NetworksSettings />
    <NetworkSettings />
    <CertificateSettings />
  </Section>
);

export const SystemBackupsPage = () => (
  <Section>
    <BackupSettings />
  </Section>
);

export const SystemCallsPage = () => (
  <Section>
    <VoiceSettings />
    <CallRecordSettings />
    <PhoneWebPasswordSettings />
  </Section>
);

/** Asterisk state, a manual "apply configuration" action and the server. */
export function SystemPage() {
  const { t, i18n } = useTranslation();
  const status = useQuery({
    queryKey: ["status"],
    queryFn: () => apiGet<Status>("/status"),
    refetchInterval: 10_000,
  });
  const apply = useMutation({
    mutationFn: () => apiPost<ApplyResult>("/asterisk/apply?force=true"),
    onSuccess: () => void status.refetch(),
  });
  const fmt = (iso: string | null) =>
    iso ? formatTime(iso, i18n.language) : t("common.unknown");
  const a = status.data?.asterisk;

  return (
    <Section>
      <dl className={`${card} grid gap-3 p-5 sm:grid-cols-2`}>
        <dt className="text-muted">{t("system.asterisk")}</dt>
        <dd data-testid="asterisk-state">{a ? t(`system.state.${a.state}`) : t("common.loading")}</dd>
        <dt className="text-muted">{t("system.version")}</dt>
        <dd>
          <bdi>{a?.version ?? t("common.unknown")}</bdi>
        </dd>
        <dt className="text-muted">{t("system.startedAt")}</dt>
        <dd>{fmt(a?.started_at ?? null)}</dd>
        <dt className="text-muted">{t("system.lastReload")}</dt>
        <dd>{fmt(a?.last_reload_at ?? null)}</dd>
      </dl>
      <div className="space-y-2">
        <p className="text-sm text-ink2">{t("system.applyHelp")}</p>
        <button
          type="button"
          onClick={() => apply.mutate()}
          disabled={apply.isPending}
          className={btn.primary}
        >
          {apply.isPending ? t("system.applying") : t("system.apply")}
        </button>
        {apply.isSuccess && (
          <p role="status" className="text-good">
            {t("system.applied", { count: apply.data.extensions })}
          </p>
        )}
        {apply.isError && (
          <p role="alert" className="text-bad">
            {t(errorKey(apply.error, APPLY_ERRORS))}
          </p>
        )}
      </div>
      <InstallationSettings />
      <HostSettings />
    </Section>
  );
}

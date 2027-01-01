import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { BACKUPS_KEY, backupsApi } from "../../api/backups";
import { CERTIFICATE_KEY, certificateApi } from "../../api/certificate";
import type { ExtensionStatus } from "../../api/extensions";
import { formatWait, type QueueStatus } from "../../api/queues";
import { PROMPTS_KEY, promptsApi } from "../../api/prompts";
import { RECORDING_SETTINGS_KEY, recordingsApi } from "../../api/recordings";
import type { ServerState, Status } from "../../api/status";
import type { TrunkStatus } from "../../api/trunks";
import { checkedByHand, UPDATE_KEY, updateApi } from "../../api/update";
import { useAuth } from "../../auth";
import { Dot } from "../../components/Form";
import { formatGb } from "../../format";
import type { PagePath } from "../../permissions";
import { Panel } from "./parts";
import type { HealthView } from "./ServerPanel";

type Item = {
  id: string;
  level: "bad" | "warn" | "good";
  text: string;
  detail?: string;
  link?: { to: PagePath; label: string };
  /** An answer that ends the notice for good. */
  dismiss?: { label: string; run: () => void };
};

const DOT = { bad: "bg-bad", warn: "bg-warn", good: "bg-good" };
const ORDER = { bad: 0, warn: 1, good: 2 };
/** At most this many extensions by name; the rest is counted. */
const OFFLINE_SHOWN = 4;
const TRUNK_DOWN = { rejected: "bad", unreachable: "bad", not_registered: "warn" } as const;

/** What needs somebody to do something, the most serious first. */
export function Attention({
  asterisk,
  health,
  extensions,
  trunks,
  queues,
  server,
  complete,
  className,
}: {
  asterisk: Status["asterisk"] | undefined;
  health: HealthView;
  extensions: ExtensionStatus[];
  trunks: TrunkStatus[];
  queues: QueueStatus[];
  server: ServerState | undefined;
  /** Every answer is here: only then may the list say that all is well. */
  complete: boolean;
  className?: string;
}) {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const certificate = useQuery({ queryKey: CERTIFICATE_KEY, queryFn: certificateApi.get, enabled: can("system.network") });
  const backups = useQuery({ queryKey: BACKUPS_KEY, queryFn: backupsApi.get, enabled: can("system.backups") });
  const update = useQuery({ queryKey: UPDATE_KEY, queryFn: updateApi.get, enabled: can("system.update") });
  const prompts = useQuery({ queryKey: PROMPTS_KEY, queryFn: promptsApi.get, enabled: can("system.settings") });
  const recordings = useQuery({ queryKey: RECORDING_SETTINGS_KEY, queryFn: recordingsApi.settings, enabled: can("recordings.settings") });
  const queryClient = useQueryClient();
  const noThanks = useMutation({
    mutationFn: promptsApi.noThanks,
    onSettled: () => queryClient.invalidateQueries({ queryKey: PROMPTS_KEY }),
  });
  const num = (n: number) => n.toLocaleString(i18n.language);

  const items: Item[] = [];
  if (asterisk?.state === "down") items.push({ id: "asterisk", level: "bad", text: t("dashboard.asteriskDown") });
  if (health === "degraded" || health === "unreachable")
    items.push({ id: "health", level: "bad", text: t(`health.${health}`) });

  const disk = server?.disk;
  if (disk && disk.level !== "ok")
    items.push({
      id: "disk",
      level: disk.level === "critical" ? "bad" : "warn",
      text: t(`dashboard.disk.${disk.level}`, {
        percent: (disk.percent / 100).toLocaleString(i18n.language, { style: "percent", maximumFractionDigits: 1 }),
      }),
      detail: t("dashboard.freeOf", {
        free: formatGb(disk.free, i18n.language),
        total: formatGb(disk.total, i18n.language),
      }),
    });

  for (const trunk of trunks) {
    if (trunk.state in TRUNK_DOWN)
      items.push({
        id: `trunk-${trunk.name}`,
        level: TRUNK_DOWN[trunk.state as keyof typeof TRUNK_DOWN],
        text: t("dashboard.trunkDown", { name: trunk.label }),
        detail: t(`trunks.state.${trunk.state}`),
        link: can("trunks.view") ? { to: "/trunks", label: "dashboard.trunkOpen" } : undefined,
      });
  }

  // Extensions without a desk phone (a softphone, or not used yet) are often offline: no notice.
  const offline = extensions.filter((e) => e.has_phone && (e.state === "offline" || e.state === "unreachable"));
  if (offline.length)
    items.push({
      id: "phones-offline",
      level: "warn",
      text: t("dashboard.phoneOffline", { count: offline.length, n: num(offline.length) }),
      detail: t("dashboard.phoneOfflineList", {
        list: offline
          .slice(0, OFFLINE_SHOWN)
          .map((e) =>
            e.display_name && e.display_name !== e.number
              ? t("dashboard.phoneOfflineName", { number: e.number, name: e.display_name })
              : e.number,
          )
          .join(t("dashboard.listSeparator")),
        context: offline.length > OFFLINE_SHOWN ? "more" : undefined,
        more: num(offline.length - OFFLINE_SHOWN),
      }),
      link: can("phones.view") ? { to: "/phones", label: "dashboard.phonesOpen" } : undefined,
    });

  for (const queue of queues) {
    if (queue.waiting > 0 && !queue.members.some((m) => m.state === "available"))
      items.push({
        id: `queue-${queue.number}`,
        level: "warn",
        text: t("dashboard.queueBusy", { name: queue.name }),
        detail: t("dashboard.queueBusyDetail", {
          count: queue.waiting,
          n: num(queue.waiting),
          time: formatWait(queue.longest_wait_seconds ?? 0),
        }),
      });
  }

  if (backups.data?.problems.length)
    items.push({
      id: "backup-notice",
      level: "warn",
      text: t("dashboard.backupNotice"),
      link: { to: "/system/backups", label: "dashboard.backupOpen" },
    });
  const room = recordings.data?.level;
  if (room && room !== "ok" && (recordings.data?.all || recordings.data?.used_bytes))
    items.push({
      id: "recordings-notice",
      level: room === "near" ? "warn" : "bad",
      text: t("dashboard.recordingsNotice"),
      detail: t(`recordings.level.${room}`),
      link: can("recordings.listen") ? { to: "/recordings", label: "dashboard.recordingsOpen" } : undefined,
    });
  if (certificate.data?.https && certificate.data.problems.length)
    items.push({
      id: "certificate-notice",
      level: "warn",
      text: t("dashboard.certificateNotice"),
      link: { to: "/system/network", label: "dashboard.certificateOpen" },
    });
  if (update.data?.latest && !update.data.unavailable && !update.data.running)
    items.push({
      id: "update-notice",
      level: "good",
      text: t("dashboard.updateNotice", { version: update.data.latest.version }),
      link: { to: "/system/update", label: "dashboard.updateOpen" },
    });
  else if (update.data && !update.data.running && checkedByHand(update.data))
    items.push({
      id: "update-by-hand",
      level: "warn",
      text: t("dashboard.updateByHand"),
      link: { to: "/system/update", label: "dashboard.updateOpen" },
    });
  if (prompts.data?.suggest)
    items.push({
      id: "voice-notice",
      level: "good",
      text: t("dashboard.voiceNotice"),
      link: { to: "/system/calls", label: "dashboard.voiceOpen" },
      dismiss: { label: "dashboard.voiceNoThanks", run: () => noThanks.mutate() },
    });
  items.sort((a, b) => ORDER[a.level] - ORDER[b.level]);

  // Nothing is asked where the role has no say.
  const adminKnown = [certificate, backups, update].every((q) => q.isSuccess || (q.isPending && q.fetchStatus === "idle"));
  return (
    <Panel title={t("dashboard.attention")} testId="attention" className={className}>
      {items.length > 0 ? (
        <ul aria-live="polite" className="divide-y divide-line">
          {items.map((item) => (
            <li key={item.id} data-testid={item.id} className="flex gap-2.5 py-3 first:pt-0 last:pb-0">
              <span className="pt-0.5">
                <Dot className={DOT[item.level]} />
              </span>
              <div className="min-w-0">
                {item.level === "bad" && <span className="sr-only">{t("dashboard.serious")} </span>}
                {item.text}
                {(item.detail || item.link || item.dismiss) && (
                  <p className="text-[0.8125rem] text-muted">
                    {item.detail} {item.link && (
                      <Link to={item.link.to} className="text-link underline">
                        {t(item.link.label)}
                      </Link>
                    )}{" "}
                    {item.dismiss && (
                      <button type="button" className="text-link underline" onClick={item.dismiss.run}>
                        {t(item.dismiss.label)}
                      </button>
                    )}
                  </p>
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : complete && adminKnown ? (
        <p className="flex items-center gap-2.5">
          <Dot className={DOT.good} />
          {t("dashboard.allWell")}
        </p>
      ) : (
        <p className="text-muted">{t("dashboard.notAllKnown")}</p>
      )}
    </Panel>
  );
}

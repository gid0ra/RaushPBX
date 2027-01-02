import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import type { Callers } from "../../api/callers";
import {
  type Extension,
  EXTENSION_ERRORS,
  type ExtensionState,
  type ExtensionStatus,
  extensionsApi,
} from "../../api/extensions";
import { formatMac, phonesApi } from "../../api/phones";
import { callQueuesApi, ringGroupsApi } from "../../api/queues";
import { voicemailApi } from "../../api/voicemail";
import { useAuth } from "../../auth";
import { useCallerText } from "../../components/CallerRule";
import { btn } from "../../components/Dialog";
import { card, Dot, ErrorAlert, Ltr, type Tone } from "../../components/Form";
import { overPage } from "../../components/FormPanel";
import { Spinner } from "../../components/Spinner";
import { formatTime } from "../../format";
import type { Open } from "./ExtensionsPage";

export const STATE_DOT: Record<ExtensionState, string> = {
  online: "bg-good",
  unreachable: "bg-warn",
  offline: "bg-off",
  disabled: "bg-off",
  unknown: "bg-off",
};

export const STATE_TONE: Record<ExtensionState, Tone> = {
  online: "good",
  unreachable: "warn",
  offline: "off",
  disabled: "off",
  unknown: "off",
};

export const stateOf = (ext: Extension, status: ExtensionStatus | undefined): ExtensionState =>
  !ext.enabled ? "disabled" : (status?.state ?? "unknown");

const SHORT_TIME: Intl.DateTimeFormatOptions = { dateStyle: "short", timeStyle: "short" };

/** Everything the PBX knows about one extension, with what can be done to it: beside the list, or
 * over the page on a small screen. */
export function ExtensionPanel({
  number,
  listed,
  status,
  onOpen,
  onClose,
}: {
  number: string;
  /** The extension as the list has it; it may be on another page of the list. */
  listed: Extension | undefined;
  status: ExtensionStatus | undefined;
  onOpen: (open: Open) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const canManage = can("extensions.manage");
  const canReport = can("reports.view");
  const canSeeSecrets = can("extensions.secrets");
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const own = useQuery({
    queryKey: ["extensions", "one", number],
    queryFn: () => extensionsApi.get(number),
    enabled: !listed,
  });
  const ext = listed ?? own.data;
  const state = ext && stateOf(ext, status);

  return (
    <aside
      aria-labelledby="ext-panel-title"
      data-testid="ext-panel"
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
      className={`${card} w-96 shrink-0 space-y-4 p-5 max-xl:max-w-md max-xl:overflow-y-auto ${overPage}`}
    >
      <div className="flex items-start gap-3">
        <div className="me-auto min-w-0">
          <h2 id="ext-panel-title" ref={heading} tabIndex={-1} className="text-xl font-bold outline-none">
            <bdi dir="ltr">{number}</bdi>
            {ext && ext.display_name !== number && (
              <>
                {" · "}
                <bdi>{ext.display_name}</bdi>
              </>
            )}
          </h2>
          {state && (
            <p className="flex items-center gap-2">
              <Dot className={STATE_DOT[state]} />
              {t(`extensions.state.${state}`)}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={t("common.close")}
          className="flex size-11 items-center justify-center rounded-md text-xl leading-none text-muted hover:bg-key"
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>
      {!ext && own.isError && <ErrorAlert error={own.error} known={EXTENSION_ERRORS} />}
      {!ext && own.isPending && <Spinner />}
      {ext && (
        <>
          <Devices number={number} status={status} />
          <Part title={t("extensions.panel.calls")}>
            <Item label={t("extensions.form.permission")}>{t(`permission.${ext.call_permission}`)}</Item>
            <Item label={t("extensions.panel.callerId")}>
              {ext.outbound_caller_id ? (
                <bdi dir="ltr">{ext.outbound_caller_id}</bdi>
              ) : (
                t("extensions.panel.trunkNumber")
              )}
            </Item>
            <Item label={t("extensions.form.callWaiting")}>{t(`callWaiting.${ext.call_waiting}`)}</Item>
            <Item label={t("recordings.rule")}>{t(`recordings.rule.${ext.recording ?? "default"}`)}</Item>
            <Item label={t("callers.rule")}>{t(ext.callers ? "callers.rule.chosen" : "callers.rule.all")}</Item>
            <Item label={t("extensions.voicemail")}>
              {ext.voicemail ? <Messages number={number} /> : t("extensions.panel.voicemailOff")}
            </Item>
          </Part>
          {ext.callers && <MayCall rule={ext.callers} />}
          <Membership number={number} />
          {canReport && (
            <p className="flex flex-wrap gap-x-5 gap-y-1">
              <Link to={`/reports/extensions?n=${number}`} className="text-link">
                {t("extensions.panel.report")}
              </Link>
              <Link to={`/calls?extension=${number}`} className="text-link">
                {t("extensions.panel.callsToday")}
              </Link>
            </p>
          )}
          {(canManage || canSeeSecrets) && (
            <div className="flex flex-wrap gap-2">
              {canManage && (
                <button
                  type="button"
                  className={`${btn.primary} grow`}
                  onClick={() => onOpen({ kind: "edit", extension: ext })}
                >
                  {t("common.edit")}
                </button>
              )}
              {canSeeSecrets && (
                <button type="button" className={btn.secondary} onClick={() => onOpen({ kind: "secret", number })}>
                  {t("extensions.password")}
                </button>
              )}
              {canSeeSecrets && ext.voicemail && (
                <button type="button" className={btn.secondary} onClick={() => onOpen({ kind: "pin", number })}>
                  {t("extensions.pin")}
                </button>
              )}
              {canManage && (
                <button
                  type="button"
                  className={`${btn.secondary} text-bad`}
                  onClick={() => onOpen({ kind: "delete", extension: ext })}
                >
                  {t("common.delete")}
                </button>
              )}
            </div>
          )}
        </>
      )}
    </aside>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="font-semibold">{title}</h3>
      <dl>{children}</dl>
    </section>
  );
}

function Item({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-line py-2">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 text-end wrap-anywhere">{children}</dd>
    </div>
  );
}

/** What is registered now, and the desk phone that is set up for the extension. */
function Devices({ number, status }: { number: string; status: ExtensionStatus | undefined }) {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const phones = useQuery({
    queryKey: ["phones", "list"],
    queryFn: phonesApi.list,
    enabled: can("phones.view"),
  });
  const mine = phones.data?.filter((p) => p.extension === number) ?? [];
  const contacts = status?.contacts ?? [];
  return (
    <Part title={t("extensions.device")}>
      {status && contacts.length === 0 && (
        <Item label={t("extensions.panel.registered")}>{t("extensions.panel.nothing")}</Item>
      )}
      {contacts.map((c, i) => (
        <Item key={i} label={t("extensions.panel.registered")}>
          <Ltr>{c.user_agent}</Ltr>
          <Ltr className="text-muted">{[c.ip, c.port].filter(Boolean).join(":")}</Ltr>
          {c.rtt_ms !== null && (
            <span className="text-muted">
              {t("extensions.panel.latency", { ms: Math.round(c.rtt_ms).toLocaleString(i18n.language) })}
            </span>
          )}
        </Item>
      ))}
      {mine.map((p) => (
        <Item key={p.mac} label={t("extensions.panel.phone")}>
          <Link to="/phones" className="text-link">
            <bdi>
              {t(`phones.vendor.${p.vendor}`)} {p.model}
            </bdi>
          </Link>
          <Ltr className="text-muted">{formatMac(p.mac)}</Ltr>
          <span className="text-muted">
            {p.fetched_at
              ? t("extensions.panel.fetched", { when: formatTime(p.fetched_at, i18n.language, SHORT_TIME) })
              : t("phones.neverFetchedShort")}
          </span>
        </Item>
      ))}
    </Part>
  );
}

function Messages({ number }: { number: string }) {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const boxes = useQuery({
    queryKey: ["voicemail", "mailboxes"],
    queryFn: voicemailApi.mailboxes,
    enabled: can("voicemail.view"),
  });
  const box = boxes.data?.find((b) => b.number === number);
  if (!box) return t("extensions.voicemailOn");
  const num = (n: number) => n.toLocaleString(i18n.language);
  return (
    <Link to="/voicemail" className="text-link">
      {t("extensions.panel.messages", { fresh: num(box.new), old: num(box.old) })}
    </Link>
  );
}

/** Who may call the extension, and where the others go. */
function MayCall({ rule }: { rule: Callers }) {
  const { t } = useTranslation();
  const text = useCallerText()(rule);
  return (
    <Part title={t("callers.rule.chosen")}>
      <Item label={t("callers.allowed")}>{text.who}</Item>
      <Item label={t("callers.other")}>{text.other}</Item>
      <Item label={t("callers.outside")}>{text.outside}</Item>
    </Part>
  );
}

const QUEUES = "/queues";
const GROUPS = "/ring-groups";

/** The queues and ring groups that ring this extension. */
function Membership({ number }: { number: string }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [seeQueues, seeGroups] = [can("queues.view"), can("groups.view")];
  const queues = useQuery({ queryKey: ["queues", "list"], queryFn: callQueuesApi.list, enabled: seeQueues });
  const groups = useQuery({ queryKey: ["ringGroups", "list"], queryFn: ringGroupsApi.list, enabled: seeGroups });
  const names = (all: { number: string; name: string; members: string[] }[]) =>
    all.filter((x) => x.members.includes(number)).map((x) => x.name || x.number);
  const row = (label: string, to: string, all: { number: string; name: string; members: string[] }[]) => (
    <Item label={label}>
      {names(all).length > 0 ? (
        <Link to={to} className="text-link">
          {names(all).join(t("calls.only.separator"))}
        </Link>
      ) : (
        t("extensions.panel.none")
      )}
    </Item>
  );
  if (!queues.data && !groups.data) return null;
  const queueRow = queues.data && row(t("nav.queues"), QUEUES, queues.data);
  const groupRow = groups.data && row(t("nav.ringGroups"), GROUPS, groups.data);
  return (
    <Part title={t("extensions.panel.member")}>
      {queueRow}
      {groupRow}
    </Part>
  );
}

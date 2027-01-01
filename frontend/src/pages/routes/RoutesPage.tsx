import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type Extension, extensionsApi } from "../../api/extensions";
import { cleanDest, type Destination, destinationComplete, type Menu, menusApi, schedulesApi } from "../../api/ivr";
import {
  type CallSettings,
  callSettingsApi,
  type InboundRoute,
  inboundApi,
  type OutboundRoute,
  outboundApi,
  TRUNK_ERRORS,
  trunksApi,
  validateMaxOutbound,
} from "../../api/trunks";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { DestinationPicker, useDestLabel } from "../../components/DestinationPicker";
import { btn, inputClass } from "../../components/Dialog";
import {
  card,
  describedBy,
  EmptyNote,
  ErrorAlert,
  Field,
  Ltr,
  rowClass,
  tableWrap,
  theadClass,
} from "../../components/Form";
import { Spinner } from "../../components/Spinner";
import { UnsavedChanges } from "../../components/UnsavedChanges";
import { InboundRouteDialog } from "./InboundRouteDialog";
import { OutboundRouteDialog } from "./OutboundRouteDialog";
import { PageHead } from "../../components/PageHead";

type Open =
  | { kind: "out-create" }
  | { kind: "out-edit"; route: OutboundRoute }
  | { kind: "out-delete"; route: OutboundRoute }
  | { kind: "in-create" }
  | { kind: "in-edit"; route: InboundRoute }
  | { kind: "in-delete"; route: InboundRoute }
  | null;

export function RoutesPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canManage = can("routes.manage");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const outbound = useQuery({ queryKey: ["routes", "outbound"], queryFn: outboundApi.list });
  const inbound = useQuery({ queryKey: ["routes", "inbound"], queryFn: inboundApi.list });
  const settings = useQuery({ queryKey: ["routes", "settings"], queryFn: callSettingsApi.get });
  const trunks = useQuery({ queryKey: ["trunks", "list"], queryFn: trunksApi.list });
  const extensions = useQuery({ queryKey: ["extensions", "all"], queryFn: extensionsApi.all });
  const menus = useQuery({ queryKey: ["menus", "list"], queryFn: menusApi.list });
  const schedules = useQuery({ queryKey: ["schedules", "list"], queryFn: schedulesApi.list });
  const close = () => setOpen(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["routes"] });
  const trunkLabel = (n: string) => trunks.data?.find((x) => x.name === n)?.label ?? n;
  const lists = { extensions: extensions.data ?? [], menus: menus.data ?? [] };
  const destLabel = useDestLabel(lists);
  const scheduleName = (id: number | null) => schedules.data?.find((s) => s.id === id)?.name ?? "";
  const canRoute = !!(extensions.data?.length || menus.data?.length);

  return (
    <section className="space-y-10">
      <PageHead title={t("routes.title")} />

      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="me-auto text-lg font-semibold">{t("routes.outbound")}</h2>
          {canManage && (
            <button
              type="button"
              className={btn.primary}
              disabled={!trunks.data?.length}
              onClick={() => setOpen({ kind: "out-create" })}
            >
              {t("routes.create")}
            </button>
          )}
        </div>
        <p className="text-sm text-ink2">{t("routes.intro")}</p>
        {canManage && trunks.data?.length === 0 && <EmptyNote>{t("routes.needTrunk")}</EmptyNote>}
        {outbound.isError && <ErrorAlert error={outbound.error} known={TRUNK_ERRORS} />}
        {outbound.isPending ? (
          <Spinner />
        ) : outbound.data?.length === 0 ? (
          <EmptyNote>{t("routes.empty")}</EmptyNote>
        ) : (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("routes.field.position")}</th>
                  <th className="p-3 text-start">{t("trunks.field.label")}</th>
                  <th className="p-3 text-start">{t("routes.field.patterns")}</th>
                  <th className="p-3 text-start">{t("routes.field.trunks")}</th>
                  <th className="p-3 text-start">{t("trunks.status")}</th>
                  {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
                </tr>
              </thead>
              <tbody>
                {outbound.data?.map((route) => (
                  <tr key={route.name} className={rowClass} data-testid={`route-${route.name}`}>
                    <td data-label={t("routes.field.position")} className="p-3">{route.position.toLocaleString(i18n.language)}</td>
                    <td data-label={t("trunks.field.label")} className="p-3">{route.label}</td>
                    <td data-label={t("routes.field.patterns")} className="p-3">
                      <div>
                        {route.patterns.map((p, i) => (
                          <Ltr key={i}>
                            {`${p.prefix ? `${p.prefix} + ` : ""}${p.match}${p.prepend ? ` → ${p.prepend}…` : ""}`}
                          </Ltr>
                        ))}
                      </div>
                    </td>
                    <td data-label={t("routes.field.trunks")} className="p-3">{route.trunks.map(trunkLabel).join(t("routes.thenTrunk"))}</td>
                    <td data-label={t("trunks.status")} className="p-3">{route.enabled ? t("routes.active") : t("routes.inactive")}</td>
                    {canManage && (
                      <td className="p-3">
                        <div className="flex justify-end gap-2">
                          <button type="button" className={btn.small} onClick={() => setOpen({ kind: "out-edit", route })}>
                            {t("common.edit")}
                          </button>
                          <button type="button" className={btn.small} onClick={() => setOpen({ kind: "out-delete", route })}>
                            {t("common.delete")}
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="me-auto text-lg font-semibold">{t("inbound.title")}</h2>
          {canManage && (
            <button
              type="button"
              className={btn.primary}
              disabled={!canRoute}
              onClick={() => setOpen({ kind: "in-create" })}
            >
              {t("inbound.create")}
            </button>
          )}
        </div>
        <p className="text-sm text-ink2">{t("inbound.intro")}</p>
        {inbound.isError && <ErrorAlert error={inbound.error} known={TRUNK_ERRORS} />}
        {inbound.isPending ? (
          <Spinner />
        ) : inbound.data?.length === 0 ? (
          <EmptyNote>{t("inbound.empty")}</EmptyNote>
        ) : (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("inbound.field.did")}</th>
                  <th className="p-3 text-start">{t("trunks.field.label")}</th>
                  <th className="p-3 text-start">{t("inbound.field.destination")}</th>
                  <th className="p-3 text-start">{t("inbound.field.schedule")}</th>
                  <th className="p-3 text-start">{t("trunks.status")}</th>
                  {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
                </tr>
              </thead>
              <tbody>
                {inbound.data?.map((route) => (
                  <tr key={route.did} className={rowClass} data-testid={`inbound-${route.did}`}>
                    <td data-label={t("inbound.field.did")} className="p-3">
                      <Ltr className="font-semibold">{route.did}</Ltr>
                    </td>
                    <td data-label={t("trunks.field.label")} className="p-3">{route.label}</td>
                    <td data-label={t("inbound.field.destination")} className="p-3">{destLabel(route.destination)}</td>
                    <td data-label={t("inbound.field.schedule")} className="p-3">
                      {route.schedule_id == null
                        ? t("inbound.form.alwaysOpen")
                        : t("inbound.closedGoesTo", {
                            name: scheduleName(route.schedule_id),
                            dest: destLabel(route.closed_destination),
                          })}
                    </td>
                    <td data-label={t("trunks.status")} className="p-3">{route.enabled ? t("routes.active") : t("routes.inactive")}</td>
                    {canManage && (
                      <td className="p-3">
                        <div className="flex justify-end gap-2">
                          <button type="button" className={btn.small} onClick={() => setOpen({ kind: "in-edit", route })}>
                            {t("common.edit")}
                          </button>
                          <button type="button" className={btn.small} onClick={() => setOpen({ kind: "in-delete", route })}>
                            {t("common.delete")}
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {settings.data && (
        <CallSettingsForm
          initial={settings.data}
          extensions={extensions.data ?? []}
          menus={menus.data ?? []}
          readOnly={!can("system.manage")}
        />
      )}

      {open?.kind === "out-create" && <OutboundRouteDialog trunks={trunks.data ?? []} onClose={close} />}
      {open?.kind === "out-edit" && <OutboundRouteDialog route={open.route} trunks={trunks.data ?? []} onClose={close} />}
      {open?.kind === "out-delete" && (
        <ConfirmDelete
          title={t("routes.deleteTitle", { name: open.route.label })}
          message={t("routes.deleteConfirm", { name: open.route.label })}
          remove={() => outboundApi.remove(open.route.name)}
          onDone={refresh}
          onClose={close}
          known={TRUNK_ERRORS}
        />
      )}
      {(open?.kind === "in-create" || open?.kind === "in-edit") && (
        <InboundRouteDialog
          route={open.kind === "in-edit" ? open.route : undefined}
          extensions={extensions.data ?? []}
          menus={menus.data ?? []}
          schedules={schedules.data ?? []}
          onClose={close}
        />
      )}
      {open?.kind === "in-delete" && (
        <ConfirmDelete
          title={t("inbound.deleteTitle", { did: open.route.did })}
          message={t("inbound.deleteConfirm", { did: open.route.did })}
          remove={() => inboundApi.remove(open.route.did)}
          onDone={refresh}
          onClose={close}
          known={TRUNK_ERRORS}
        />
      )}
    </section>
  );
}

/** The same destination, whatever order its fields came in. */
function sameDest(a: Destination, b: Destination): boolean {
  const fields = (d: Destination) => JSON.stringify(Object.entries(cleanDest(d)).sort());
  return fields(a) === fields(b);
}

function CallSettingsForm({
  initial,
  extensions,
  menus,
  readOnly,
}: {
  initial: CallSettings;
  extensions: Extension[];
  menus: Menu[];
  readOnly: boolean;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [max, setMax] = useState(initial.max_outbound_calls == null ? "" : String(initial.max_outbound_calls));
  const [fallback, setFallback] = useState<Destination>(initial.inbound_default);
  const [waiting, setWaiting] = useState(initial.call_waiting);
  const [messages, setMessages] = useState(initial.call_messages);
  const missing = initial.call_messages_missing ?? [];
  const [saved, setSaved] = useState(false);
  const dirty =
    !readOnly &&
    (max.trim() !== String(initial.max_outbound_calls ?? "") ||
      !sameDest(fallback, initial.inbound_default) ||
      waiting !== initial.call_waiting ||
      messages !== initial.call_messages);
  const maxError = validateMaxOutbound(max) ? undefined : "routes.settings.maxInvalid";
  const fallbackError = destinationComplete(fallback) ? undefined : "destination.needed";
  const save = useMutation({
    mutationFn: () =>
      callSettingsApi.update({
        max_outbound_calls: max.trim() ? Number(max) : null,
        inbound_default: cleanDest(fallback),
        call_waiting: waiting,
        call_messages: messages,
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(["routes", "settings"], data);
      setSaved(true);
    },
  });

  const aria = { max: describedBy("settings-max", maxError, true) };

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSaved(false);
    if (!maxError && !fallbackError) save.mutate();
  }

  return (
    <form onSubmit={onSubmit} noValidate className={`${card} space-y-4 p-5`}>
      <h2 className="text-lg font-semibold">{t("routes.settings.title")}</h2>
      {save.isError && <ErrorAlert error={save.error} known={TRUNK_ERRORS} />}
      {saved && !dirty && (
        <p role="status" className="text-sm text-good">
          {t("routes.settings.saved")}
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="settings-max" label={t("routes.settings.max")} error={maxError} help={t("routes.settings.maxHelp")}>
          <input
            id="settings-max"
            className={inputClass}
            dir="ltr"
            inputMode="numeric"
            value={max}
            disabled={readOnly}
            onChange={(e) => setMax(e.target.value)}
            {...aria.max}
          />
        </Field>
        <div>
          <DestinationPicker
            id="settings-default"
            label={t("routes.settings.default")}
            value={fallback}
            onChange={setFallback}
            extensions={extensions}
            menus={menus}
            error={fallbackError}
            disabled={readOnly}
          />
          <p className="text-sm text-muted">{t("routes.settings.defaultHelp")}</p>
        </div>
      </div>
      <div>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={waiting}
            disabled={readOnly}
            onChange={(e) => setWaiting(e.target.checked)}
            aria-describedby="settings-waiting-help"
          />
          <span>{t("routes.settings.callWaiting")}</span>
        </label>
        <p id="settings-waiting-help" className="text-sm text-muted">
          {t("routes.settings.callWaitingHelp")}
        </p>
      </div>
      <div>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={messages}
            disabled={readOnly}
            onChange={(e) => setMessages(e.target.checked)}
            aria-describedby="settings-messages-help"
          />
          <span>{t("routes.settings.messages")}</span>
        </label>
        <p id="settings-messages-help" className="text-sm text-muted">
          {t("routes.settings.messagesHelp")}
        </p>
        {messages && missing.length > 0 && (
          <div role="status" className="mt-1 text-sm text-warn">
            <p>{t("routes.settings.messagesMissing")}</p>
            <ul className="list-disc ps-5">
              {missing.map((name) => (
                <li key={name}>
                  {t(`callMessages.${name}`)} (<bdi dir="ltr">{name}</bdi>)
                </li>
              ))}
            </ul>
            {!readOnly && (
              <Link to="/system/prompts" className="underline">
                {t("routes.settings.messagesFix")}
              </Link>
            )}
          </div>
        )}
      </div>
      <UnsavedChanges dirty={dirty} />
      {!readOnly && (
        <div className="flex justify-end">
          <button type="submit" disabled={save.isPending} className={btn.primary}>
            {save.isPending ? t("common.saving") : t("common.save")}
          </button>
        </div>
      )}
    </form>
  );
}

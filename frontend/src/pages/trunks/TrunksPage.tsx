import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type Trunk, TRUNK_ERRORS, type TrunkState, trunksApi } from "../../api/trunks";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { btn, Dialog } from "../../components/Dialog";
import { Dot, EmptyNote, ErrorAlert, Ltr, rowClass, tableWrap, theadClass } from "../../components/Form";
import { SecretView } from "../../components/SecretView";
import { Spinner } from "../../components/Spinner";
import { TrunkForm } from "./TrunkForm";
import { Beside } from "../../components/FormPanel";
import { useUnsaved } from "../../components/Unsaved";
import { PageHead } from "../../components/PageHead";

export const TRUNK_DOT: Record<TrunkState, string> = {
  registered: "bg-good",
  reachable: "bg-good",
  rejected: "bg-bad",
  unreachable: "bg-bad",
  not_registered: "bg-warn",
  unknown: "bg-off",
  disabled: "bg-off",
};

type Open =
  | { kind: "create" }
  | { kind: "edit"; trunk: Trunk }
  | { kind: "delete"; trunk: Trunk }
  | { kind: "secret"; trunk: Trunk }
  | null;

export function TrunkStateLabel({ state }: { state: TrunkState }) {
  const { t } = useTranslation();
  return (
    <span className="inline-flex items-center gap-2">
      <Dot className={TRUNK_DOT[state]} />
      {t(`trunks.state.${state}`)}
    </span>
  );
}

export function TrunksPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canManage = can("trunks.manage");
  const canSeeSecrets = can("trunks.secrets");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const list = useQuery({ queryKey: ["trunks", "list"], queryFn: trunksApi.list });
  const status = useQuery({ queryKey: ["trunks", "status"], queryFn: trunksApi.status, refetchInterval: 5_000 });
  const stateOf = (name: string): TrunkState =>
    status.data?.items.find((s) => s.name === name)?.state ?? "unknown";
  const close = () => setOpen(null);
  const unsaved = useUnsaved();
  const go = (next: Open) => unsaved.leave(() => setOpen(next));

  return (
    <section className="space-y-4">
      <PageHead title={t("trunks.title")}>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => go({ kind: "create" })}>
            {t("trunks.create")}
          </button>
        )}
      </PageHead>
      <p className="text-sm text-ink2">{t("trunks.intro")}</p>

      <Beside
        panel={
          (open?.kind === "create" || open?.kind === "edit") && (
            <TrunkForm
              key={open.kind === "edit" ? open.trunk.name : "new"}
              trunk={open.kind === "edit" ? open.trunk : undefined}
              unsaved={unsaved}
              onClose={close}
            />
          )
        }
      >
        {list.isError && <ErrorAlert error={list.error} known={TRUNK_ERRORS} />}
        {list.isPending ? (
          <Spinner />
        ) : list.data && list.data.length === 0 ? (
          <EmptyNote>{t("trunks.empty")}</EmptyNote>
        ) : (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("trunks.field.label")}</th>
                  <th className="extra p-3 text-start">{t("trunks.field.type")}</th>
                  <th className="p-3 text-start">{t("trunks.field.host")}</th>
                  <th className="p-3 text-start">{t("trunks.status")}</th>
                  <th className="extra p-3 text-start">{t("trunks.field.max_channels")}</th>
                  {(canManage || canSeeSecrets) && <th className="p-3 text-end">{t("extensions.actions")}</th>}
                </tr>
              </thead>
              <tbody>
                {list.data?.map((trunk) => (
                  <tr key={trunk.name} className={`${rowClass} ${open?.kind === "edit" && open.trunk.name === trunk.name ? "bg-sel text-on-sel" : ""}`} data-testid={`trunk-${trunk.name}`}>
                    <td data-label={t("trunks.field.label")} className="p-3">
                      <span className="block font-medium">{trunk.label}</span>
                      <Ltr className="text-xs text-muted">{trunk.name}</Ltr>
                    </td>
                    <td data-label={t("trunks.field.type")} className="extra p-3">{t(`trunks.type.${trunk.type}`)}</td>
                    <td data-label={t("trunks.field.host")} className="p-3">
                      <Ltr>{`${trunk.host}:${trunk.port}`}</Ltr>
                    </td>
                    <td data-label={t("trunks.status")} className="p-3">
                      <TrunkStateLabel state={trunk.enabled ? stateOf(trunk.name) : "disabled"} />
                    </td>
                    <td data-label={t("trunks.field.max_channels")} className="extra p-3">{trunk.max_channels?.toLocaleString(i18n.language) ?? t("trunks.noLimit")}</td>
                    {(canManage || canSeeSecrets) && (
                      <td className="p-3">
                        <div className="flex justify-end gap-2">
                          {canManage && (
                            <button type="button" className={btn.small} onClick={() => go({ kind: "edit", trunk })}>
                              {t("common.edit")}
                            </button>
                          )}
                          {canSeeSecrets && trunk.has_password && (
                            <button type="button" className={btn.small} onClick={() => go({ kind: "secret", trunk })}>
                              {t("extensions.password")}
                            </button>
                          )}
                          {canManage && (
                            <button type="button" className={btn.small} onClick={() => go({ kind: "delete", trunk })}>
                              {t("common.delete")}
                            </button>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-xs text-muted">{t("dashboard.refreshNote")}</p>
      </Beside>

      {unsaved.question}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("trunks.deleteTitle", { name: open.trunk.label })}
          message={t("trunks.deleteConfirm", { name: open.trunk.label })}
          remove={() => trunksApi.remove(open.trunk.name)}
          onDone={() => {
            void queryClient.invalidateQueries({ queryKey: ["trunks"] });
            void queryClient.invalidateQueries({ queryKey: ["routes"] });
          }}
          onClose={close}
          known={TRUNK_ERRORS}
        />
      )}
      {open?.kind === "secret" && <TrunkSecretDialog trunk={open.trunk} onClose={close} />}
    </section>
  );
}

function TrunkSecretDialog({ trunk, onClose }: { trunk: Trunk; onClose: () => void }) {
  const { t } = useTranslation();
  const [show, setShow] = useState(false);
  const secret = useQuery({
    queryKey: ["trunks", "secret", trunk.name],
    queryFn: () => trunksApi.reveal(trunk.name),
    enabled: show,
    gcTime: 0,
    staleTime: 0,
  });
  return (
    <Dialog
      title={t("trunks.secretTitle", { name: trunk.label })}
      onClose={onClose}
      footer={
        <button type="button" onClick={onClose} className={btn.secondary}>
          {t("common.close")}
        </button>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink2">{t("trunks.secretNote")}</p>
        {!show ? (
          <button type="button" className={btn.primary} onClick={() => setShow(true)}>
            {t("trunks.reveal")}
          </button>
        ) : secret.isError ? (
          <ErrorAlert error={secret.error} known={TRUNK_ERRORS} />
        ) : secret.data?.password ? (
          <SecretView password={secret.data.password} />
        ) : (
          <Spinner />
        )}
      </div>
    </Dialog>
  );
}

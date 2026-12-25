import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import {
  EXPORT_URL,
  EXPORT_WITH_SECRETS_URL,
  type Extension,
  EXTENSION_ERRORS,
  type ExtensionState,
  type ExtensionStatus,
  extensionsApi,
  TEMPLATE_URL,
} from "../../api/extensions";
import { useAuth } from "../../auth";
import { btn, inputClass } from "../../components/Dialog";
import { ImportDialog } from "../../components/ImportDialog";
import { Spinner } from "../../components/Spinner";
import { DeleteDialog } from "./DeleteDialog";
import { ExtensionFormDialog } from "./ExtensionFormDialog";
import { PinDialog } from "./PinDialog";
import { SecretDialog } from "./SecretDialog";

export const PAGE_SIZE = 25;
const EXTENSIONS_KEY = ["extensions"] as const;

type Open =
  | { kind: "create" }
  | { kind: "edit"; extension: Extension }
  | { kind: "delete"; extension: Extension }
  | { kind: "secret"; number: string; initial?: string }
  | { kind: "pin"; number: string }
  | { kind: "import" }
  | null;

const STATE_DOT: Record<ExtensionState, string> = {
  online: "bg-emerald-500",
  unreachable: "bg-amber-500",
  offline: "bg-slate-400",
  disabled: "bg-slate-300 dark:bg-slate-600",
  unknown: "bg-slate-300 dark:bg-slate-600",
};

function useDebounced(value: string, ms: number): string {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}

export function ExtensionsPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const isAdmin = can("admin");
  const [searchInput, setSearchInput] = useState("");
  const search = useDebounced(searchInput.trim(), 300);
  // The page belongs to one search; a new search starts again at page 1.
  const [paging, setPaging] = useState({ search: "", page: 1 });
  const page = paging.search === search ? paging.page : 1;
  const setPage = (p: number) => setPaging({ search, page: p });
  const [open, setOpen] = useState<Open>(null);

  const list = useQuery({
    queryKey: ["extensions", "list", search, page],
    queryFn: () => extensionsApi.list(search, page, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  const status = useQuery({
    queryKey: ["extensions", "status"],
    queryFn: extensionsApi.status,
    refetchInterval: 10_000,
  });
  const statusByNumber = useMemo(
    () => new Map((status.data?.items ?? []).map((s) => [s.number, s])),
    [status.data],
  );

  const total = list.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const close = () => setOpen(null);

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="me-auto text-2xl font-bold">{t("extensions.title")}</h1>
        {isAdmin && (
          <>
            <button type="button" className={btn.primary} onClick={() => setOpen({ kind: "create" })}>
              {t("extensions.create")}
            </button>
            <button type="button" className={btn.secondary} onClick={() => setOpen({ kind: "import" })}>
              {t("import.open")}
            </button>
          </>
        )}
        <a href={EXPORT_URL} download className={btn.secondary}>
          {t("extensions.export")}
        </a>
        {isAdmin && (
          <a href={EXPORT_WITH_SECRETS_URL} download className={btn.secondary}>
            {t("extensions.exportSecrets")}
          </a>
        )}
      </div>

      <div>
        <label htmlFor="ext-search" className="sr-only">
          {t("extensions.search")}
        </label>
        <input
          id="ext-search"
          type="search"
          className={`${inputClass} max-w-sm`}
          placeholder={t("extensions.search")}
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
        />
      </div>

      {list.isError && (
        <p role="alert" className="text-red-700 dark:text-red-400">
          {t(errorKey(list.error, EXTENSION_ERRORS))}
        </p>
      )}
      {list.isPending ? (
        <Spinner />
      ) : list.data && list.data.items.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-slate-500 dark:border-slate-600">
          {search ? t("extensions.noMatch") : t("extensions.empty")}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-slate-600 dark:bg-slate-900 dark:text-slate-300">
              <tr>
                <th className="p-3 text-start">{t("extensions.number")}</th>
                <th className="p-3 text-start">{t("extensions.name")}</th>
                <th className="p-3 text-start">{t("extensions.status")}</th>
                <th className="p-3 text-start">{t("extensions.device")}</th>
                <th className="p-3 text-start">{t("extensions.form.permission")}</th>
                <th className="p-3 text-start">{t("extensions.voicemail")}</th>
                {isAdmin && <th className="p-3 text-end">{t("extensions.actions")}</th>}
              </tr>
            </thead>
            <tbody>
              {list.data?.items.map((ext) => (
                <Row
                  key={ext.number}
                  ext={ext}
                  status={statusByNumber.get(ext.number)}
                  isAdmin={isAdmin}
                  onOpen={setOpen}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > PAGE_SIZE && (
        <nav aria-label={t("extensions.paging")} className="flex items-center justify-center gap-3">
          <button
            type="button"
            className={btn.small}
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
          >
            {t("common.previous")}
          </button>
          <span>{t("extensions.pageOf", { page, pages })}</span>
          <button
            type="button"
            className={btn.small}
            disabled={page >= pages}
            onClick={() => setPage(page + 1)}
          >
            {t("common.next")}
          </button>
        </nav>
      )}
      <p className="text-sm text-slate-500">{t("extensions.total", { count: total })}</p>

      {open?.kind === "create" && (
        <ExtensionFormDialog
          onClose={close}
          onCreated={(number, password) => setOpen({ kind: "secret", number, initial: password })}
        />
      )}
      {open?.kind === "edit" && <ExtensionFormDialog extension={open.extension} onClose={close} />}
      {open?.kind === "delete" && <DeleteDialog extension={open.extension} onClose={close} />}
      {open?.kind === "secret" && (
        <SecretDialog number={open.number} initial={open.initial} onClose={close} />
      )}
      {open?.kind === "pin" && <PinDialog number={open.number} onClose={close} />}
      {open?.kind === "import" && (
        <ImportDialog
          onClose={close}
          importFile={extensionsApi.import}
          templateUrl={TEMPLATE_URL}
          help={t("import.help")}
          known={EXTENSION_ERRORS}
          queryKey={EXTENSIONS_KEY}
        />
      )}
    </section>
  );
}

function Row({
  ext,
  status,
  isAdmin,
  onOpen,
}: {
  ext: Extension;
  status: ExtensionStatus | undefined;
  isAdmin: boolean;
  onOpen: (open: Open) => void;
}) {
  const { t } = useTranslation();
  const state: ExtensionState = !ext.enabled ? "disabled" : (status?.state ?? "unknown");
  const contact = status?.contacts[0];
  return (
    <tr className="border-t border-slate-200 dark:border-slate-700" data-testid={`ext-${ext.number}`}>
      <td className="p-3 font-mono" dir="ltr">
        <span className="block text-start">{ext.number}</span>
      </td>
      <td className="p-3">{ext.display_name}</td>
      <td className="p-3">
        <span className="inline-flex items-center gap-2">
          <span aria-hidden="true" className={`inline-block size-2.5 rounded-full ${STATE_DOT[state]}`} />
          {t(`extensions.state.${state}`)}
        </span>
      </td>
      <td className="p-3 text-slate-600 dark:text-slate-300">
        {contact ? (
          <span dir="ltr" className="block text-start">
            {[contact.ip, contact.user_agent].filter(Boolean).join(" · ")}
          </span>
        ) : null}
      </td>
      <td className="p-3">{ext.call_permission ? t(`permission.${ext.call_permission}`) : null}</td>
      <td className="p-3">{ext.voicemail ? t("extensions.voicemailOn") : null}</td>
      {isAdmin && (
        <td className="p-3">
          <div className="flex justify-end gap-2">
            <button type="button" className={btn.small} onClick={() => onOpen({ kind: "edit", extension: ext })}>
              {t("common.edit")}
            </button>
            <button
              type="button"
              className={btn.small}
              onClick={() => onOpen({ kind: "secret", number: ext.number })}
            >
              {t("extensions.password")}
            </button>
            {ext.voicemail && (
              <button type="button" className={btn.small} onClick={() => onOpen({ kind: "pin", number: ext.number })}>
                {t("extensions.pin")}
              </button>
            )}
            <button
              type="button"
              className={btn.small}
              onClick={() => onOpen({ kind: "delete", extension: ext })}
            >
              {t("common.delete")}
            </button>
          </div>
        </td>
      )}
    </tr>
  );
}

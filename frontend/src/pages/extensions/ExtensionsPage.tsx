import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { errorKey } from "../../api/client";
import {
  DEPARTMENTS_KEY,
  EXPORT_URL,
  EXPORT_WITH_SECRETS_URL,
  type Extension,
  EXTENSION_ERRORS,
  type ExtensionStatus,
  extensionsApi,
  TEMPLATE_URL,
} from "../../api/extensions";
import { useAuth } from "../../auth";
import { useConfirmed } from "../../components/ConfirmPassword";
import { btn, inputClass } from "../../components/Dialog";
import { ImportDialog } from "../../components/ImportDialog";
import { Spinner } from "../../components/Spinner";
import { DeleteDialog } from "./DeleteDialog";
import { ExtensionPanel, STATE_DOT, stateOf } from "./ExtensionPanel";
import { ExtensionForm } from "./ExtensionForm";
import { MadeGuide, MadeUserDialog } from "./MadeNow";
import { type Made, NewExtensionForm } from "./NewExtensionForm";
import { PinDialog } from "./PinDialog";
import { SecretDialog } from "./SecretDialog";
import { Dot, EmptyNote, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Beside } from "../../components/FormPanel";
import { useUnsaved } from "../../components/Unsaved";
import { PageHead } from "../../components/PageHead";

export const PAGE_SIZE = 25;
const EXTENSIONS_KEY = ["extensions"] as const;
const EXTENSION = /^\d{1,8}$/;

/** The form or dialog that is open. */
export type Open =
  | { kind: "create" }
  | { kind: "edit"; extension: Extension }
  | { kind: "delete"; extension: Extension }
  | { kind: "secret"; number: string }
  /** After an extension was made: first the password of its user, then how to connect its phone. */
  | { kind: "user" | "guide"; made: Made }
  | { kind: "pin"; number: string }
  | { kind: "import" }
  | null;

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
  const canManage = can("extensions.manage");
  const [searchInput, setSearchInput] = useState("");
  const search = useDebounced(searchInput.trim(), 300);
  const [department, setDepartment] = useState("");
  // The page belongs to one search; a new search starts again at page 1.
  const shown = JSON.stringify([search, department]);
  const [paging, setPaging] = useState({ shown, page: 1 });
  const page = paging.shown === shown ? paging.page : 1;
  const setPage = (p: number) => setPaging({ shown, page: p });
  const [open, setOpen] = useState<Open>(null);
  const [made, setMade] = useState<Made | null>(null);
  const canGuide = can("phones.secrets");

  const list = useQuery({
    queryKey: ["extensions", "list", search, department, page],
    queryFn: () => extensionsApi.list(search, department, page, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  const departments = useQuery({ queryKey: DEPARTMENTS_KEY, queryFn: extensionsApi.departments });
  // One that is filtered by stays in the list, also when the last extension has left it.
  const choices = [...new Set([...(departments.data ?? []), ...(department ? [department] : [])])];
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
  const unsaved = useUnsaved();
  const { leave } = unsaved;
  const { confirmed, question } = useConfirmed();

  // The chosen extension is in the address, so other pages can link to it.
  const [params, setParams] = useSearchParams();
  const wanted = params.get("n") ?? "";
  const number = EXTENSION.test(wanted) ? wanted : "";
  const select = (n: string) => setParams(n ? { n } : {}, { replace: true });
  function deselect() {
    document.getElementById(`ext-open-${number}`)?.focus();
    select("");
  }

  const guide = (now: Made): Open => ((now.phone || now.softphone) && canGuide ? { kind: "guide", made: now } : null);
  function onMade(now: Made) {
    setMade(now);
    select(now.extension.number);
    setOpen(now.user ? { kind: "user", made: now } : guide(now));
  }

  return (
    <section className="space-y-4">
      <PageHead title={t("extensions.title")}>
        {canManage && (
          <>
            <button type="button" className={btn.primary} onClick={() => leave(() => setOpen({ kind: "create" }))}>
              {t("extensions.create")}
            </button>
            <button type="button" className={btn.secondary} onClick={() => leave(() => setOpen({ kind: "import" }))}>
              {t("import.open")}
            </button>
          </>
        )}
        <a href={EXPORT_URL} download className={btn.secondary}>
          {t("extensions.export")}
        </a>
        {can("extensions.secrets") && (
          <a href={EXPORT_WITH_SECRETS_URL} download className={btn.secondary}>
            {t("extensions.exportSecrets")}
          </a>
        )}
      </PageHead>

      <Beside
        panel={
          open?.kind === "create" ? (
            <NewExtensionForm unsaved={unsaved} confirmed={confirmed} onMade={onMade} onClose={close} />
          ) : open?.kind === "edit" ? (
            <ExtensionForm
              key={open.extension.number}
              extension={open.extension}
              status={statusByNumber.get(open.extension.number)}
              unsaved={unsaved}
              onClose={close}
            />
          ) : (
            number && (
              <ExtensionPanel
                key={number}
                number={number}
                listed={list.data?.items.find((x) => x.number === number)}
                status={statusByNumber.get(number)}
                made={made?.extension.number === number ? made : undefined}
                onOpen={setOpen}
                onClose={deselect}
              />
            )
          )
        }
      >
        <div className="flex flex-wrap gap-3">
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
          {choices.length > 0 && (
            <>
              <label htmlFor="ext-filter" className="sr-only">
                {t("extensions.department")}
              </label>
              <select
                id="ext-filter"
                className={`${inputClass} max-w-60`}
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              >
                <option value="">{t("extensions.allDepartments")}</option>
                {choices.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </>
          )}
        </div>
          {list.isError && (
            <p role="alert" className="text-bad">
              {t(errorKey(list.error, EXTENSION_ERRORS))}
            </p>
          )}
          {list.isPending ? (
            <Spinner />
          ) : list.data && list.data.items.length === 0 ? (
            <EmptyNote>
              {search || department ? t("extensions.noMatch") : t("extensions.empty")}
            </EmptyNote>
          ) : (
            <div className={tableWrap}>
              <table className="w-full text-sm">
                <thead className={theadClass}>
                  <tr>
                    <th className="p-3 text-start">{t("extensions.number")}</th>
                    <th className="p-3 text-start">{t("extensions.name")}</th>
                    <th className="extra p-3 text-start max-sm:hidden">{t("extensions.department")}</th>
                    <th className="p-3 text-start">{t("extensions.status")}</th>
                    <th className="extra p-3 text-start max-sm:hidden">{t("extensions.device")}</th>
                    <th className="extra p-3 text-start max-sm:hidden">{t("extensions.form.permission")}</th>
                    <th className="extra p-3 text-start max-sm:hidden">{t("extensions.voicemail")}</th>
                  </tr>
                </thead>
                <tbody>
                  {list.data?.items.map((ext) => (
                    <Row
                      key={ext.number}
                      ext={ext}
                      status={statusByNumber.get(ext.number)}
                      selected={ext.number === number}
                      onSelect={() =>
                        leave(() => {
                          close();
                          select(ext.number);
                        })
                      }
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
          <p className="text-sm text-muted">{t("extensions.total", { count: total })}</p>
      </Beside>

      {unsaved.question}
      {question}
      {open?.kind === "user" && open.made.user && (
        <MadeUserDialog user={open.made.user} onClose={() => setOpen(guide(open.made))} />
      )}
      {open?.kind === "guide" && (
        <MadeGuide made={open.made} status={statusByNumber.get(open.made.extension.number)} onClose={close} />
      )}
      {open?.kind === "delete" && <DeleteDialog extension={open.extension} onClose={close} onDeleted={() => select("")} />}
      {open?.kind === "secret" && (
        <SecretDialog number={open.number} onClose={close} />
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
  selected,
  onSelect,
}: {
  ext: Extension;
  status: ExtensionStatus | undefined;
  selected: boolean;
  onSelect: () => void;
}) {
  const { t } = useTranslation();
  const state = stateOf(ext, status);
  const contact = status?.contacts[0];
  return (
    // The button is for the keyboard and screen readers; with a mouse the whole row works.
    <tr
      className={`${rowClass} cursor-pointer ${selected ? "bg-sel text-on-sel" : "hover:bg-key"}`}
      data-testid={`ext-${ext.number}`}
      onClick={onSelect}
    >
      <th scope="row" className="p-3 text-start font-semibold">
        <button
          type="button"
          id={`ext-open-${ext.number}`}
          aria-pressed={selected}
          aria-label={t("extensions.show", { number: ext.number, name: ext.display_name })}
          className="cursor-pointer underline-offset-4 hover:underline"
        >
          <bdi dir="ltr">{ext.number}</bdi>
        </button>
      </th>
      <td className="p-3">{ext.display_name}</td>
      <td className="extra p-3 max-sm:hidden">{ext.department}</td>
      <td className="p-3">
        <span className="inline-flex items-center gap-2">
          <Dot className={STATE_DOT[state]} />
          {t(`extensions.state.${state}`)}
        </span>
      </td>
      <td className="extra p-3 max-sm:hidden">
        {contact ? (
          <span dir="ltr" className="block text-start">
            {contact.user_agent || contact.ip}
          </span>
        ) : null}
      </td>
      <td className="extra p-3 max-sm:hidden">{ext.call_permission ? t(`permission.${ext.call_permission}`) : null}</td>
      <td className="extra p-3 max-sm:hidden">{ext.voicemail ? t("extensions.voicemailOn") : null}</td>
    </tr>
  );
}

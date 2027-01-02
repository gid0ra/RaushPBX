import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type Level,
  levelOf,
  type PanelRole,
  ROLE_ERRORS,
  ROLES_KEY,
  rolesApi,
  SECRETS,
  SECTION_NAMES,
  SECTIONS,
  setLevel,
  setRight,
  SYSTEM,
} from "../../api/roles";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { useConfirmed } from "../../components/ConfirmPassword";
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, note as box, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Beside, fields, FormGroup, FormPanel, Switch } from "../../components/FormPanel";
import { PageHead } from "../../components/PageHead";
import { Segments } from "../../components/Segments";
import { Spinner } from "../../components/Spinner";
import { type Unsaved, useUnsaved } from "../../components/Unsaved";

type Open =
  | { kind: "create"; from?: PanelRole }
  | { kind: "edit"; role: PanelRole }
  | { kind: "delete"; role: PanelRole }
  | null;

const LEVELS: Level[] = ["none", "view", "manage"];
const NAME_MAX = 64;
const NOTE_MAX = 200;
/** What only this role has is left out of a copy of it. */
const ADMIN = "admin";

/** The two fixed roles are named by the panel, the others by whoever made them. */
function useRoleName() {
  const { t } = useTranslation();
  return (role: PanelRole) => (role.fixed ? t(`role.${role.key}`) : role.name);
}

export function RolesPage() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const list = useQuery({ queryKey: ROLES_KEY, queryFn: rolesApi.list });
  const nameOf = useRoleName();
  const unsaved = useUnsaved();
  const { confirmed, question } = useConfirmed();
  const go = (next: Open) => unsaved.leave(() => setOpen(next));
  const close = () => setOpen(null);
  const editing = open?.kind === "edit" ? open.role.key : "";

  return (
    <section className="space-y-4">
      <PageHead title={t("roles.title")}>
        <button type="button" className={btn.primary} onClick={() => go({ kind: "create" })}>
          {t("roles.create")}
        </button>
      </PageHead>
      <p className="text-sm text-ink2">{t("roles.intro")}</p>
      <Beside
        panel={
          list.data &&
          (open?.kind === "create" || open?.kind === "edit") && (
            <RoleForm
              key={`${open.kind} ${open.kind === "edit" ? open.role.key : (open.from?.key ?? "")}`}
              role={open.kind === "edit" ? open.role : undefined}
              from={open.kind === "create" ? open.from : undefined}
              grantable={list.data.grantable}
              unsaved={unsaved}
              confirmed={confirmed}
              onClose={close}
            />
          )
        }
      >
        {list.isError && <ErrorAlert error={list.error} known={ROLE_ERRORS} />}
        {list.isPending && <Spinner />}
        {list.data && (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("roles.field.name")}</th>
                  <th className="extra p-3 text-start">{t("roles.field.access")}</th>
                  <th className="p-3 text-start">{t("roles.field.users")}</th>
                  <th className="p-3 text-end">{t("extensions.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {list.data.roles.map((role) => (
                  <tr
                    key={role.key}
                    className={`${rowClass} ${editing === role.key ? "bg-sel text-on-sel" : ""}`}
                    data-testid={`role-${role.key}`}
                  >
                    <td data-label={t("roles.field.name")} className="p-3">
                      <bdi className="font-semibold">{nameOf(role)}</bdi>
                      {role.note && <bdi className="block text-xs text-muted">{role.note}</bdi>}
                    </td>
                    <td data-label={t("roles.field.access")} className="extra p-3">
                      <Access role={role} />
                    </td>
                    <td data-label={t("roles.field.users")} className="p-3">
                      {role.users.toLocaleString(i18n.language)}
                    </td>
                    <td className="p-3">
                      <div className="flex flex-wrap justify-end gap-2">
                        {role.may_change && (
                          <button type="button" className={btn.small} onClick={() => go({ kind: "edit", role })}>
                            {t("common.edit")}
                          </button>
                        )}
                        <button type="button" className={btn.small} onClick={() => go({ kind: "create", from: role })}>
                          {t("roles.copy")}
                        </button>
                        {role.may_change && (
                          <button type="button" className={btn.small} onClick={() => go({ kind: "delete", role })}>
                            {t("common.delete")}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {list.data?.roles.every((role) => role.fixed) && <EmptyNote>{t("roles.empty")}</EmptyNote>}
      </Beside>

      {unsaved.question}
      {question}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("roles.deleteTitle", { name: open.role.name })}
          message={t("roles.deleteConfirm")}
          remove={() => rolesApi.remove(open.role.key)}
          onDone={() => void queryClient.invalidateQueries({ queryKey: ROLES_KEY })}
          onClose={close}
          known={ROLE_ERRORS}
        />
      )}
    </section>
  );
}

/** What a role may do, in two lines. */
function Access({ role }: { role: PanelRole }) {
  const { t } = useTranslation();
  if (role.fixed) return t(`roles.access.${role.key}`);
  const at = (level: Level) => SECTION_NAMES.filter((s) => levelOf(role.permissions, s) === level).map((s) => t(SECTIONS[s]));
  const more = [...SECRETS, ...SYSTEM].filter((p) => p !== "settings.view" && role.permissions.includes(p));
  const lines = [
    { key: "roles.access.manage", names: at("manage") },
    { key: "roles.access.view", names: at("view") },
    { key: "roles.access.more", names: more.map((p) => t(`roles.right.${p}`)) },
  ];
  return lines
    .filter(({ names }) => names.length > 0)
    .map(({ key, names }) => (
      <span key={key} className="block">
        {t(key, { names: names.join(t("members.separator")) })}
      </span>
    ));
}

function RoleForm({
  role,
  from,
  grantable,
  unsaved,
  confirmed,
  onClose,
}: {
  role?: PanelRole;
  /** The role it starts as a copy of. */
  from?: PanelRole;
  grantable: string[];
  unsaved: Unsaved;
  confirmed: ReturnType<typeof useConfirmed>["confirmed"];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const nameOf = useRoleName();
  const [name, setName] = useState(role?.name ?? "");
  const [note, setNote] = useState(role?.note ?? "");
  const [permissions, setPermissions] = useState<string[]>(
    () => role?.permissions ?? (from?.permissions ?? []).filter((p) => grantable.includes(p)),
  );
  const [touched, setTouched] = useState(false);
  const has = (p: string) => permissions.includes(p);
  const may = (p: string) => grantable.includes(p);

  const clean = name.trim();
  const nameError = !clean || clean.length > NAME_MAX ? "errors.role.invalid_name" : undefined;
  const noteError = note.trim().length > NOTE_MAX ? "errors.role.invalid_note" : undefined;
  const nothing = permissions.length === 0;
  const aria = {
    name: describedBy("role-name", touched ? nameError : undefined),
    note: describedBy("role-note", touched ? noteError : undefined),
  };

  const save = useMutation({
    mutationFn: () => {
      const body = { name: clean, note: note.trim(), permissions };
      return role ? confirmed(() => rolesApi.update(role.key, body)) : rolesApi.create(body);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ROLES_KEY });
      onClose();
    },
  });

  function onSubmit() {
    setTouched(true);
    if (!nameError && !noteError && !nothing) save.mutate();
  }

  const right = (p: string) => {
    // The system settings cannot be changed without being seen.
    const needed = p === "settings.view" && permissions.some((x) => x.startsWith("system."));
    return (
      <Switch
        key={p}
        id={`role-${p.replace(".", "-")}`}
        label={t(`roles.right.${p}`)}
        help={p === "users.manage" || p === "extensions.secrets" ? t(`roles.rightHelp.${p}`) : undefined}
        checked={has(p)}
        disabled={needed}
        onChange={(on) => setPermissions(setRight(permissions, p, on))}
      />
    );
  };
  const secrets = SECRETS.filter(may);
  const system = SYSTEM.filter(may);

  return (
    <FormPanel
      title={role ? t("roles.editTitle", { name: role.name }) : t("roles.createTitle")}
      initial={role?.name.trim().charAt(0)}
      sub={from && t("roles.copyOf", { name: nameOf(from) })}
      values={{ name, note, permissions: [...permissions].sort() }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={ROLE_ERRORS} />}
      {from?.key === ADMIN && <p className={`${box.info} text-sm`}>{t("roles.copyOfAdmin")}</p>}
      <div className={fields}>
        <Field id="role-name" label={t("roles.field.name")} error={touched ? nameError : undefined}>
          <input id="role-name" className={inputClass} value={name} onChange={(e) => setName(e.target.value)} {...aria.name} />
        </Field>
        <Field id="role-note" label={t("roles.field.note")} error={touched ? noteError : undefined}>
          <input id="role-note" className={inputClass} value={note} onChange={(e) => setNote(e.target.value)} {...aria.note} />
        </Field>
      </div>
      {touched && nothing && (
        <p role="alert" className={box.bad}>
          {t("errors.role.empty")}
        </p>
      )}
      <FormGroup title={t("roles.sections")}>
        <ul className="space-y-1.5">
          {SECTION_NAMES.filter((s) => may(`${s}.view`)).map((s) => (
            <li key={s} className="flex flex-wrap items-center gap-x-3" data-testid={`section-${s}`}>
              <span className="me-auto">{t(SECTIONS[s])}</span>
              <Segments
                label={t(SECTIONS[s])}
                options={LEVELS.filter((l) => l === "none" || may(`${s}.${l}`)).map((l) => ({
                  value: l,
                  label: t(`roles.level.${l}`),
                }))}
                value={levelOf(permissions, s)}
                onChange={(level) => setPermissions(setLevel(permissions, s, level))}
              />
            </li>
          ))}
        </ul>
      </FormGroup>
      {secrets.length > 0 && <FormGroup title={t("roles.secrets")}>{secrets.map(right)}</FormGroup>}
      {system.length > 0 && <FormGroup title={t("roles.system")}>{system.map(right)}</FormGroup>}
      <p className="text-[0.8125rem] text-muted">{t("roles.onlyAdmin")}</p>
    </FormPanel>
  );
}

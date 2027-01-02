import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type NewPassword, type PanelUser, USER_ERRORS, type UserList, USERS_KEY, usersApi } from "../../api/users";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { useConfirmed } from "../../components/ConfirmPassword";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field, note, Pill, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Beside, FormPanel, Switch } from "../../components/FormPanel";
import { PageHead } from "../../components/PageHead";
import { SecretView } from "../../components/SecretView";
import { Spinner } from "../../components/Spinner";
import { type Unsaved, useUnsaved } from "../../components/Unsaved";
import { formatTime, isolate } from "../../format";

type Open =
  | { kind: "create" }
  | { kind: "edit" | "password" | "delete"; user: PanelUser }
  | ({ kind: "shown" } & NewPassword)
  | null;
type Confirmed = ReturnType<typeof useConfirmed>["confirmed"];

const WHEN = { dateStyle: "medium", timeStyle: "short" } as const;
const USERNAME = /^[a-z0-9][a-z0-9._-]{2,63}$/;

/** The two fixed roles are named by the panel, the others by whoever made them. */
function useRoleName() {
  const { t } = useTranslation();
  return (key: string, name: string | null) => name ?? t(`role.${key}`);
}

export function UsersPage() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const list = useQuery({ queryKey: USERS_KEY, queryFn: usersApi.list });
  const nameOf = useRoleName();
  const unsaved = useUnsaved();
  const { confirmed, question } = useConfirmed();
  const go = (next: Open) => unsaved.leave(() => setOpen(next));
  const close = () => setOpen(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: USERS_KEY });
  const show = (made: NewPassword) => {
    refresh();
    setOpen({ kind: "shown", ...made });
  };
  const editing = open?.kind === "edit" ? open.user.id : 0;

  return (
    <section className="space-y-4">
      <PageHead title={t("users.title")}>
        <button type="button" className={btn.primary} onClick={() => go({ kind: "create" })}>
          {t("users.create")}
        </button>
      </PageHead>
      <Beside
        panel={
          list.data &&
          (open?.kind === "create" || open?.kind === "edit") && (
            <UserForm
              key={editing}
              user={open.kind === "edit" ? open.user : undefined}
              roles={list.data.roles}
              unsaved={unsaved}
              confirmed={confirmed}
              onMade={show}
              onSaved={refresh}
              onClose={close}
            />
          )
        }
      >
        {list.isError && <ErrorAlert error={list.error} known={USER_ERRORS} />}
        {list.isPending && <Spinner />}
        {list.data && (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("users.field.username")}</th>
                  <th className="p-3 text-start">{t("users.field.role")}</th>
                  <th className="p-3 text-start">{t("users.field.state")}</th>
                  <th className="extra p-3 text-start">{t("users.field.lastLogin")}</th>
                  <th className="p-3 text-end">{t("extensions.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {list.data.users.map((user) => (
                  <tr
                    key={user.id}
                    className={`${rowClass} ${editing === user.id ? "bg-sel text-on-sel" : ""}`}
                    data-testid={`user-${user.username}`}
                  >
                    <td data-label={t("users.field.username")} className="p-3">
                      <bdi className="font-semibold">{user.username}</bdi>
                      {user.own && <span className="block text-xs text-muted">{t("users.own")}</span>}
                    </td>
                    <td data-label={t("users.field.role")} className="p-3">
                      <bdi>{nameOf(user.role, user.role_name)}</bdi>
                    </td>
                    <td data-label={t("users.field.state")} className="p-3">
                      <Pill tone={user.is_active ? "good" : "off"}>
                        {user.is_active ? t("users.active") : t("users.disabled")}
                      </Pill>
                      {user.must_change_password && (
                        <span className="block text-xs text-muted">{t("users.mustChange")}</span>
                      )}
                    </td>
                    <td data-label={t("users.field.lastLogin")} className="extra p-3">
                      {user.last_login_at
                        ? formatTime(user.last_login_at, i18n.language, WHEN)
                        : t("users.never")}
                    </td>
                    <td className="p-3">
                      {user.may_change && (
                        <div className="flex flex-wrap justify-end gap-2">
                          <button type="button" className={btn.small} onClick={() => go({ kind: "edit", user })}>
                            {t("common.edit")}
                          </button>
                          <button type="button" className={btn.small} onClick={() => go({ kind: "password", user })}>
                            {t("users.newPassword")}
                          </button>
                          <button type="button" className={btn.small} onClick={() => go({ kind: "delete", user })}>
                            {t("common.delete")}
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Beside>

      {unsaved.question}
      {open?.kind === "password" && (
        <AskNewPassword user={open.user} confirmed={confirmed} onMade={show} onClose={close} />
      )}
      {open?.kind === "shown" && (
        <Dialog
          title={t("users.passwordTitle", { name: isolate(open.user.username) })}
          onClose={close}
          footer={
            <button type="button" className={btn.primary} onClick={close}>
              {t("common.close")}
            </button>
          }
        >
          <div className="space-y-3">
            <p className={note.info}>{t("users.passwordOnce")}</p>
            <SecretView password={open.password} />
            <p className="text-sm text-ink2">{t("users.passwordFirst")}</p>
          </div>
        </Dialog>
      )}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("users.deleteTitle", { name: isolate(open.user.username) })}
          message={t("users.deleteConfirm")}
          remove={() => confirmed(() => usersApi.remove(open.user.id))}
          onDone={refresh}
          onClose={close}
          known={USER_ERRORS}
        />
      )}
      {question}
    </section>
  );
}

function AskNewPassword({
  user,
  confirmed,
  onMade,
  onClose,
}: {
  user: PanelUser;
  confirmed: Confirmed;
  onMade: (made: NewPassword) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const make = useMutation({ mutationFn: () => confirmed(() => usersApi.newPassword(user.id)), onSuccess: onMade });
  return (
    <Dialog
      title={t("users.newPasswordTitle", { name: isolate(user.username) })}
      onClose={onClose}
      footer={
        <>
          <button type="button" className={btn.secondary} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="button" className={btn.primary} disabled={make.isPending} onClick={() => make.mutate()}>
            {t("users.newPasswordGo")}
          </button>
        </>
      }
    >
      <p>{t("users.newPasswordText")}</p>
      {make.isError && (
        <div className="mt-3">
          <ErrorAlert error={make.error} known={USER_ERRORS} />
        </div>
      )}
    </Dialog>
  );
}

function UserForm({
  user,
  roles,
  unsaved,
  confirmed,
  onMade,
  onSaved,
  onClose,
}: {
  user?: PanelUser;
  roles: UserList["roles"];
  unsaved: Unsaved;
  confirmed: Confirmed;
  onMade: (made: NewPassword) => void;
  onSaved: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const nameOf = useRoleName();
  const [username, setUsername] = useState("");
  const [role, setRole] = useState(user?.role ?? "");
  const [active, setActive] = useState(user?.is_active ?? true);
  const [touched, setTouched] = useState(false);

  const clean = username.trim().toLowerCase();
  const errors = {
    username: user || USERNAME.test(clean) ? undefined : "errors.user.invalid_username",
    role: role ? undefined : "users.roleNeeded",
  };
  const shown = touched ? errors : { username: undefined, role: undefined };
  const aria = { username: describedBy("user-name", shown.username), role: describedBy("user-role", shown.role) };

  const save = useMutation({
    mutationFn: async () => {
      if (!user) return confirmed(() => usersApi.create({ username: clean, role }));
      // First what takes something away: an error in between leaves the user with less, not more.
      if (active !== user.is_active && !active) await usersApi.setActive(user.id, false);
      if (role !== user.role) await confirmed(() => usersApi.setRole(user.id, role));
      if (active !== user.is_active && active) await confirmed(() => usersApi.setActive(user.id, true));
      return null;
    },
    onSuccess: (made) => {
      if (made) return onMade(made);
      onSaved();
      onClose();
    },
    onError: onSaved,
  });

  function onSubmit() {
    setTouched(true);
    if (!errors.username && !errors.role) save.mutate();
  }

  return (
    <FormPanel
      title={user ? t("users.editTitle", { name: isolate(user.username) }) : t("users.createTitle")}
      initial={user?.username.charAt(0).toUpperCase()}
      values={{ username, role, active }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={USER_ERRORS} />}
      {!user && (
        <Field id="user-name" label={t("users.field.username")} error={shown.username}>
          <input
            id="user-name"
            dir="ltr"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            className={inputClass}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            {...aria.username}
          />
        </Field>
      )}
      <Field id="user-role" label={t("users.field.role")} error={shown.role}>
        <select id="user-role" className={inputClass} value={role} onChange={(e) => setRole(e.target.value)} {...aria.role}>
          {!role && <option value="">{t("users.chooseRole")}</option>}
          {roles.map((r) => (
            <option key={r.key} value={r.key}>
              {nameOf(r.key, r.name)}
            </option>
          ))}
        </select>
      </Field>
      {user ? (
        <Switch id="user-active" label={t("users.active")} help={t("users.activeHelp")} checked={active} onChange={setActive} />
      ) : (
        <p className="text-[0.8125rem] text-muted">{t("users.createHelp")}</p>
      )}
    </FormPanel>
  );
}

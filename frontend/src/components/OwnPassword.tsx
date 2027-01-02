import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { Me } from "../api/client";
import { useAuth } from "../auth";
import { btn, Dialog, inputClass } from "./Dialog";
import { describedBy, ErrorAlert, Field } from "./Form";

const MIN = 12;
const ERRORS = [
  "auth.wrong_password",
  "auth.too_many_attempts",
  "password.too_short",
  "password.too_long",
  "password.is_username",
  "password.common",
  "password.same",
];

/** The user's own password, from the user menu. */
export function OwnPassword({ user, onClose }: { user: Me; onClose: () => void }) {
  const { t } = useTranslation();
  const [changed, setChanged] = useState(false);
  if (!changed)
    return (
      <Dialog title={t("password.title")} onClose={onClose}>
        <PasswordForm user={user} onCancel={onClose} onDone={() => setChanged(true)} />
      </Dialog>
    );
  return (
    <Dialog
      title={t("password.title")}
      onClose={onClose}
      footer={
        <button type="button" className={btn.primary} onClick={onClose}>
          {t("common.close")}
        </button>
      }
    >
      <p role="status">{t("password.changed")}</p>
    </Dialog>
  );
}

export function PasswordForm({ user, onCancel, onDone }: { user: Me; onCancel?: () => void; onDone?: () => void }) {
  const { t } = useTranslation();
  const { changePassword } = useAuth();
  const [values, setValues] = useState({ current: "", next: "", again: "" });
  const [show, setShow] = useState(false);
  const [tried, setTried] = useState(false);
  const change = useMutation({ mutationFn: () => changePassword(values.current, values.next), onSuccess: onDone });

  const errors = {
    current: values.current ? undefined : "password.currentNeeded",
    next: values.next.length >= MIN ? undefined : "errors.password.too_short",
    again: values.again === values.next ? undefined : "setup.passwordsDiffer",
  };
  const field = (name: keyof typeof values, label: string, autoComplete: string, help?: string) => {
    const id = `own-password-${name}`;
    const error = tried ? errors[name] : undefined;
    return (
      <Field key={id} id={id} label={label} error={error} help={help}>
        <input
          id={id}
          type={show ? "text" : "password"}
          dir="ltr"
          autoComplete={autoComplete}
          autoCapitalize="none"
          spellCheck={false}
          className={inputClass}
          value={values[name]}
          onChange={(e) => setValues({ ...values, [name]: e.target.value })}
          {...describedBy(id, error, help)}
        />
      </Field>
    );
  };

  const fields = [
    field("current", t("password.current"), "current-password"),
    field("next", t("password.new"), "new-password", t("setup.passwordHelp")),
    field("again", t("password.again"), "new-password"),
  ];

  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        setTried(true);
        if (!Object.values(errors).some(Boolean) && !change.isPending) change.mutate();
      }}
    >
      {change.isError && <ErrorAlert error={change.error} known={ERRORS} />}
      {fields}
      {/* A password manager needs to know whose password this is. */}
      <input type="text" name="username" autoComplete="username" value={user.username} readOnly hidden />
      <label className="flex min-h-11 items-center gap-2.5">
        <input type="checkbox" className="size-5 accent-accent" checked={show} onChange={(e) => setShow(e.target.checked)} />
        {t("password.show")}
      </label>
      <p className="text-sm text-ink2">{t("password.others")}</p>
      <div className="flex flex-wrap justify-end gap-2">
        {onCancel && (
          <button type="button" className={btn.secondary} onClick={onCancel}>
            {t("common.cancel")}
          </button>
        )}
        <button type="submit" className={btn.primary} disabled={change.isPending}>
          {t("password.save")}
        </button>
      </div>
    </form>
  );
}

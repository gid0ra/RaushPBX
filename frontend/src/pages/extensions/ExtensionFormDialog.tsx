import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { type Extension, EXTENSION_ERRORS, extensionsApi, validateExtension } from "../../api/extensions";
import { btn, Dialog, inputClass } from "../../components/Dialog";

/** Create (no `extension`) or edit an extension. `onCreated` gets the new SIP password. */
export function ExtensionFormDialog({
  extension,
  onClose,
  onCreated,
}: {
  extension?: Extension;
  onClose: () => void;
  onCreated?: (number: string, password: string) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!extension;
  const [number, setNumber] = useState("");
  const [name, setName] = useState(extension?.display_name ?? "");
  const [enabled, setEnabled] = useState(extension?.enabled ?? true);
  const [password, setPassword] = useState("");
  const [touched, setTouched] = useState(false);

  const fieldErrors = validateExtension({
    number: editing ? undefined : number,
    display_name: name,
    password: editing ? undefined : password,
  });
  const shown = touched ? fieldErrors : {};

  const save = useMutation({
    mutationFn: async () => {
      if (extension) {
        await extensionsApi.update(extension.number, { display_name: name.trim(), enabled });
        return null;
      }
      const created = await extensionsApi.create({
        number: number.trim(),
        display_name: name.trim(),
        enabled,
        ...(password ? { password } : {}),
      });
      return created;
    },
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ["extensions"] });
      if (created) onCreated?.(created.number, created.password);
      else onClose();
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(fieldErrors).length === 0) save.mutate();
  }

  const fieldError = (field: string) =>
    shown[field] ? (
      <span id={`ext-${field}-error`} className="text-sm text-red-700 dark:text-red-400">
        {t(shown[field])}
      </span>
    ) : null;

  const numberError = fieldError("number");
  const nameError = fieldError("display_name");
  const passwordError = fieldError("password");

  return (
    <Dialog
      title={editing ? t("extensions.editTitle", { number: extension.number }) : t("extensions.createTitle")}
      onClose={onClose}
    >
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && (
          <p role="alert" className="rounded-md bg-red-100 p-3 text-red-900 dark:bg-red-900/40 dark:text-red-100">
            {t(errorKey(save.error, EXTENSION_ERRORS))}
          </p>
        )}
        {!editing && (
          <div>
            <label htmlFor="ext-number" className="text-sm font-medium">
              {t("extensions.number")}
            </label>
            <input
              id="ext-number"
              className={inputClass}
              inputMode="numeric"
              dir="ltr"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              aria-invalid={!!shown.number}
              aria-describedby={shown.number ? "ext-number-error" : "ext-number-help"}
            />
            {numberError ?? (
              <span id="ext-number-help" className="text-sm text-slate-500">
                {t("extensions.form.numberHelp")}
              </span>
            )}
          </div>
        )}
        <div>
          <label htmlFor="ext-name" className="text-sm font-medium">
            {t("extensions.name")}
          </label>
          <input
            id="ext-name"
            className={inputClass}
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={!!shown.display_name}
            aria-describedby={shown.display_name ? "ext-display_name-error" : undefined}
          />
          {nameError}
        </div>
        {!editing && (
          <div>
            <label htmlFor="ext-password" className="text-sm font-medium">
              {t("extensions.form.password")}
            </label>
            <input
              id="ext-password"
              className={inputClass}
              dir="ltr"
              autoComplete="off"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={!!shown.password}
              aria-describedby={shown.password ? "ext-password-error" : "ext-password-help"}
            />
            {passwordError ?? (
              <span id="ext-password-help" className="text-sm text-slate-500">
                {t("extensions.form.passwordHelp")}
              </span>
            )}
          </div>
        )}
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          <span>{t("extensions.enabled")}</span>
        </label>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={save.isPending} className={btn.primary}>
            {save.isPending ? t("common.saving") : t("common.save")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

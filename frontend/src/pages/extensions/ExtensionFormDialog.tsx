import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import {
  CALL_WAITING,
  type CallWaiting,
  type Extension,
  EXTENSION_ERRORS,
  extensionsApi,
  validateExtension,
} from "../../api/extensions";
import { PERMISSIONS, type Permission, validateCallerId } from "../../api/trunks";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { note } from "../../components/Form";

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
  const [permission, setPermission] = useState<Permission>(extension?.call_permission ?? "national");
  const [callerId, setCallerId] = useState(extension?.outbound_caller_id ?? "");
  const [callWaiting, setCallWaiting] = useState<CallWaiting>(extension?.call_waiting ?? "default");
  const [voicemail, setVoicemail] = useState(extension?.voicemail ?? false);
  const [pin, setPin] = useState("");
  const [touched, setTouched] = useState(false);

  const fieldErrors = validateExtension({
    number: editing ? undefined : number,
    current: extension?.number,
    display_name: name,
    password: editing ? undefined : password,
    voicemail_pin: voicemail ? pin : "",
  });
  if (!validateCallerId(callerId)) fieldErrors.outbound_caller_id = "common.callerIdInvalid";
  const shown = touched ? fieldErrors : {};

  const save = useMutation({
    mutationFn: async () => {
      const common = {
        display_name: name.trim(),
        enabled,
        call_permission: permission,
        outbound_caller_id: callerId.trim() || null,
        call_waiting: callWaiting,
        voicemail,
        ...(voicemail && pin ? { voicemail_pin: pin } : {}),
      };
      if (extension) {
        await extensionsApi.update(extension.number, common);
        return null;
      }
      const created = await extensionsApi.create({
        number: number.trim(),
        ...common,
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
      <span id={`ext-${field}-error`} className="text-sm text-bad">
        {t(shown[field])}
      </span>
    ) : null;

  const numberError = fieldError("number");
  const nameError = fieldError("display_name");
  const passwordError = fieldError("password");
  const callerIdError = fieldError("outbound_caller_id");
  const pinError = fieldError("voicemail_pin");

  return (
    <Dialog
      title={editing ? t("extensions.editTitle", { number: extension.number }) : t("extensions.createTitle")}
      onClose={onClose}
    >
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && (
          <p role="alert" className={note.bad}>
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
              <span id="ext-number-help" className="text-sm text-muted">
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
              <span id="ext-password-help" className="text-sm text-muted">
                {t("extensions.form.passwordHelp")}
              </span>
            )}
          </div>
        )}
        <div>
          <label htmlFor="ext-permission" className="text-sm font-medium">
            {t("extensions.form.permission")}
          </label>
          <select
            id="ext-permission"
            className={inputClass}
            value={permission}
            onChange={(e) => setPermission(e.target.value as Permission)}
            aria-describedby="ext-permission-help"
          >
            {PERMISSIONS.map((p) => (
              <option key={p} value={p}>
                {t(`permission.${p}`)}
              </option>
            ))}
          </select>
          <span id="ext-permission-help" className="text-sm text-muted">
            {t("extensions.form.permissionHelp")}
          </span>
        </div>
        <div>
          <label htmlFor="ext-callerid" className="text-sm font-medium">
            {t("extensions.form.callerId")}
          </label>
          <input
            id="ext-callerid"
            className={inputClass}
            dir="ltr"
            inputMode="tel"
            value={callerId}
            onChange={(e) => setCallerId(e.target.value)}
            aria-invalid={!!shown.outbound_caller_id}
            aria-describedby={shown.outbound_caller_id ? "ext-outbound_caller_id-error" : "ext-callerid-help"}
          />
          {callerIdError ?? (
            <span id="ext-callerid-help" className="text-sm text-muted">
              {t("extensions.form.callerIdHelp")}
            </span>
          )}
        </div>
        <div>
          <label htmlFor="ext-waiting" className="text-sm font-medium">
            {t("extensions.form.callWaiting")}
          </label>
          <select
            id="ext-waiting"
            className={inputClass}
            value={callWaiting}
            onChange={(e) => setCallWaiting(e.target.value as CallWaiting)}
            aria-describedby="ext-waiting-help"
          >
            {CALL_WAITING.map((w) => (
              <option key={w} value={w}>
                {t(`callWaiting.${w}`)}
              </option>
            ))}
          </select>
          <span id="ext-waiting-help" className="text-sm text-muted">
            {t("extensions.form.callWaitingHelp")}
          </span>
        </div>
        <div className="space-y-2">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={voicemail}
              onChange={(e) => setVoicemail(e.target.checked)}
              aria-describedby="ext-voicemail-help"
            />
            <span>{t("extensions.form.voicemail")}</span>
          </label>
          <span id="ext-voicemail-help" className="block text-sm text-muted">
            {t("extensions.form.voicemailHelp")}
          </span>
          {voicemail && (
            <div>
              <label htmlFor="ext-pin" className="text-sm font-medium">
                {t("extensions.form.pin")}
              </label>
              <input
                id="ext-pin"
                className={inputClass}
                dir="ltr"
                inputMode="numeric"
                autoComplete="off"
                value={pin}
                onChange={(e) => setPin(e.target.value.trim())}
                aria-invalid={!!shown.voicemail_pin}
                aria-describedby={shown.voicemail_pin ? "ext-voicemail_pin-error" : "ext-pin-help"}
              />
              {pinError ?? (
                <span id="ext-pin-help" className="text-sm text-muted">
                  {editing && extension.voicemail ? t("extensions.form.pinHelpKeep") : t("extensions.form.pinHelp")}
                </span>
              )}
            </div>
          )}
        </div>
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

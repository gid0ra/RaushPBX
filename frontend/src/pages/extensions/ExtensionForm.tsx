import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { callersError, type Callers } from "../../api/callers";
import {
  CALL_WAITING,
  type CallWaiting,
  type Extension,
  EXTENSION_ERRORS,
  type ExtensionStatus,
  extensionsApi,
  validateExtension,
} from "../../api/extensions";
import type { RecordingRule as Rule } from "../../api/recordings";
import { PERMISSIONS, type Permission, validateCallerId } from "../../api/trunks";
import { useAuth } from "../../auth";
import { CallerRule } from "../../components/CallerRule";
import { inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field, Pill } from "../../components/Form";
import { fields, FormGroup, FormPanel, Switch } from "../../components/FormPanel";
import { RecordingRule } from "../../components/RecordingRule";
import type { Unsaved } from "../../components/Unsaved";
import { STATE_TONE, stateOf } from "./ExtensionPanel";

/** Create (no `extension`) or edit an extension. `onCreated` gets the new SIP password. */
export function ExtensionForm({
  extension,
  status,
  unsaved,
  onClose,
  onCreated,
}: {
  extension?: Extension;
  status?: ExtensionStatus;
  unsaved: Unsaved;
  onClose: () => void;
  onCreated?: (number: string, password: string) => void;
}) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const editing = !!extension;
  const [number, setNumber] = useState("");
  const [name, setName] = useState(extension?.display_name ?? "");
  const [enabled, setEnabled] = useState(extension?.enabled ?? true);
  const [password, setPassword] = useState("");
  const [permission, setPermission] = useState<Permission>(extension?.call_permission ?? "national");
  const [callerId, setCallerId] = useState(extension?.outbound_caller_id ?? "");
  const [callWaiting, setCallWaiting] = useState<CallWaiting>(extension?.call_waiting ?? "default");
  const [recording, setRecording] = useState<Rule>(extension?.recording ?? "default");
  const [voicemail, setVoicemail] = useState(extension?.voicemail ?? false);
  const [callers, setCallers] = useState<Callers | null>(extension?.callers ?? null);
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
  const noPlace = callersError(callers);
  if (noPlace) fieldErrors.callers = noPlace;
  const shown = touched ? fieldErrors : {};

  const save = useMutation({
    mutationFn: async () => {
      const common = {
        display_name: name.trim(),
        enabled,
        call_permission: permission,
        outbound_caller_id: callerId.trim() || null,
        call_waiting: callWaiting,
        recording,
        voicemail,
        callers,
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

  function onSubmit() {
    setTouched(true);
    if (Object.keys(fieldErrors).length === 0) save.mutate();
  }

  const state = extension && stateOf(extension, status);
  const device = status?.contacts[0]?.user_agent;
  const permissionHelp = t("extensions.form.permissionHelp");
  const waitingHelp = t("extensions.form.callWaitingHelp");
  const callerIdHelp = t("extensions.form.callerIdHelp");
  const numberHelp = t("extensions.form.numberHelp");
  const passwordHelp = t("extensions.form.passwordHelp");
  const pinHelp = t(extension?.voicemail ? "extensions.form.pinHelpKeep" : "extensions.form.pinHelp");
  const aria = {
    number: describedBy("ext-number", shown.number, numberHelp),
    name: describedBy("ext-name", shown.display_name),
    password: describedBy("ext-password", shown.password, passwordHelp),
    callerid: describedBy("ext-callerid", shown.outbound_caller_id, callerIdHelp),
    permission: describedBy("ext-permission", undefined, permissionHelp),
    waiting: describedBy("ext-waiting", undefined, waitingHelp),
    pin: describedBy("ext-pin", shown.voicemail_pin, pinHelp),
  };

  return (
    <FormPanel
      title={editing ? t("extensions.editTitle", { number: extension.number }) : t("extensions.createTitle")}
      initial={extension?.display_name.trim().charAt(0)}
      sub={
        state && (
          <>
            <Pill tone={STATE_TONE[state]}>{t(`extensions.state.${state}`)}</Pill>
            {device && <bdi dir="ltr">{device}</bdi>}
          </>
        )
      }
      values={{ number, name, password, permission, callerId, callWaiting, recording, voicemail, callers, pin, enabled }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={EXTENSION_ERRORS} />}
      <div className={fields}>
        {!editing && (
          <Field id="ext-number" label={t("extensions.number")} error={shown.number} help={numberHelp}>
            <input
              id="ext-number"
              className={inputClass}
              inputMode="numeric"
              dir="ltr"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              {...aria.number}
            />
          </Field>
        )}
        <Field id="ext-name" label={t("extensions.name")} error={shown.display_name}>
          <input
            id="ext-name"
            className={inputClass}
            value={name}
            onChange={(e) => setName(e.target.value)}
            {...aria.name}
          />
        </Field>
        {!editing && (
          <Field id="ext-password" label={t("extensions.form.password")} error={shown.password} help={passwordHelp}>
            <input
              id="ext-password"
              className={inputClass}
              dir="ltr"
              autoComplete="off"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              {...aria.password}
            />
          </Field>
        )}
        <Field
          id="ext-callerid"
          label={t("extensions.form.callerId")}
          error={shown.outbound_caller_id}
          help={callerIdHelp}
        >
          <input
            id="ext-callerid"
            className={inputClass}
            dir="ltr"
            inputMode="tel"
            value={callerId}
            onChange={(e) => setCallerId(e.target.value)}
            {...aria.callerid}
          />
        </Field>
      </div>
      <FormGroup title={t("extensions.panel.calls")}>
        <div className={fields}>
          <Field id="ext-permission" label={t("extensions.form.permission")} help={permissionHelp}>
            <select
              id="ext-permission"
              className={inputClass}
              value={permission}
              onChange={(e) => setPermission(e.target.value as Permission)}
              {...aria.permission}
            >
              {PERMISSIONS.map((p) => (
                <option key={p} value={p}>
                  {t(`permission.${p}`)}
                </option>
              ))}
            </select>
          </Field>
          <Field id="ext-waiting" label={t("extensions.form.callWaiting")} help={waitingHelp}>
            <select
              id="ext-waiting"
              className={inputClass}
              value={callWaiting}
              onChange={(e) => setCallWaiting(e.target.value as CallWaiting)}
              {...aria.waiting}
            >
              {CALL_WAITING.map((w) => (
                <option key={w} value={w}>
                  {t(`callWaiting.${w}`)}
                </option>
              ))}
            </select>
          </Field>
          {can("recordings.settings") && (
            <RecordingRule id="ext-recording" value={recording} onChange={setRecording} />
          )}
          <CallerRule
            id="ext-callers"
            number={extension?.number}
            voicemail={voicemail}
            value={callers}
            onChange={setCallers}
            error={shown.callers}
          />
        </div>
      </FormGroup>
      <FormGroup title={t("extensions.form.noAnswer")}>
        <Switch
          id="ext-voicemail"
          label={t("extensions.form.voicemail")}
          help={t("extensions.form.voicemailHelp")}
          checked={voicemail}
          onChange={setVoicemail}
        />
        {voicemail && (!editing || can("extensions.secrets")) && (
          <div className={fields}>
            <Field id="ext-pin" label={t("extensions.form.pin")} error={shown.voicemail_pin} help={pinHelp}>
              <input
                id="ext-pin"
                className={inputClass}
                dir="ltr"
                inputMode="numeric"
                autoComplete="off"
                value={pin}
                onChange={(e) => setPin(e.target.value.trim())}
                {...aria.pin}
              />
            </Field>
          </div>
        )}
      </FormGroup>
      <FormGroup title={t("extensions.status")}>
        <Switch
          id="ext-enabled"
          label={t("extensions.form.enabled")}
          help={t("extensions.form.enabledHelp")}
          checked={enabled}
          onChange={setEnabled}
        />
      </FormGroup>
    </FormPanel>
  );
}

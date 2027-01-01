import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  CODECS,
  type Trunk,
  TRUNK_ERRORS,
  TRUNK_TYPES,
  type TrunkInput,
  trunksApi,
  type TrunkType,
  validateTrunk,
} from "../../api/trunks";
import { useAuth } from "../../auth";
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field } from "../../components/Form";
import { fields, FormGroup, FormPanel, Switch, wide } from "../../components/FormPanel";
import type { Unsaved } from "../../components/Unsaved";
import { isolate } from "../../format";
import { TRUNK_TEMPLATES } from "./templates";

const orNull = (v: string) => (v.trim() ? v.trim() : null);

/** Create (no `trunk`) or edit a trunk. */
export function TrunkForm({
  trunk,
  unsaved,
  onClose,
}: {
  trunk?: Trunk;
  unsaved: Unsaved;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { can } = useAuth();
  const editing = !!trunk;
  const [template, setTemplate] = useState(TRUNK_TEMPLATES[0].id);
  const [v, setV] = useState({
    name: "",
    label: trunk?.label ?? "",
    type: (trunk?.type ?? "registration") as TrunkType,
    host: trunk?.host ?? "",
    port: String(trunk?.port ?? 5060),
    username: trunk?.username ?? "",
    auth_username: trunk?.auth_username ?? "",
    password: "",
    from_user: trunk?.from_user ?? "",
    from_domain: trunk?.from_domain ?? "",
    codecs: trunk?.codecs ?? ["alaw", "ulaw"],
    caller_id: trunk?.caller_id ?? "",
    max_channels: trunk?.max_channels == null ? "" : String(trunk.max_channels),
    enabled: trunk?.enabled ?? true,
  });
  const [removePassword, setRemovePassword] = useState(false);
  const [advanced, setAdvanced] = useState(
    !!(trunk?.auth_username || trunk?.from_user || trunk?.from_domain),
  );
  const [touched, setTouched] = useState(false);
  const set = <K extends keyof typeof v>(key: K, value: (typeof v)[K]) => setV((old) => ({ ...old, [key]: value }));

  const hasPassword = !!trunk?.has_password && !removePassword;
  const errors = validateTrunk({ ...v, name: editing ? undefined : v.name, hasPassword });
  // The saved password is not sent to another server by somebody who may not see it.
  const moved = !!trunk && (v.host.trim() !== trunk.host || Number(v.port) !== trunk.port);
  if (moved && hasPassword && !v.password && !can("trunks.secrets")) errors.password = "trunks.form.passwordAgain";
  const shown = touched ? errors : {};

  function applyTemplate(id: string) {
    setTemplate(id);
    const tpl = TRUNK_TEMPLATES.find((x) => x.id === id);
    if (!tpl) return;
    setV((old) => ({
      ...old,
      type: tpl.type,
      host: tpl.host,
      port: String(tpl.port),
      codecs: tpl.codecs,
      username: tpl.username ?? "",
    }));
  }

  const save = useMutation({
    mutationFn: async () => {
      const body: TrunkInput = {
        label: v.label.trim(),
        type: v.type,
        host: v.host.trim(),
        port: Number(v.port),
        username: orNull(v.username),
        auth_username: orNull(v.auth_username),
        from_user: orNull(v.from_user),
        from_domain: orNull(v.from_domain),
        codecs: v.codecs,
        caller_id: orNull(v.caller_id),
        max_channels: v.max_channels.trim() ? Number(v.max_channels) : null,
        enabled: v.enabled,
      };
      if (v.password) body.password = v.password;
      else if (removePassword) body.password = "";
      if (trunk) await trunksApi.update(trunk.name, body);
      else await trunksApi.create({ ...body, name: v.name.trim() });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["trunks"] });
      onClose();
    },
  });

  function onSubmit() {
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  const text = (
    key: "name" | "label" | "host" | "port" | "username" | "auth_username" | "from_user" | "from_domain" | "caller_id" | "max_channels",
    opts: { ltr?: boolean; help?: string; numeric?: boolean } = {},
  ) => {
    const id = `trunk-${key}`;
    return (
      <Field id={id} label={t(`trunks.field.${key}`)} error={shown[key]} help={opts.help}>
        <input
          id={id}
          className={inputClass}
          dir={opts.ltr === false ? undefined : "ltr"}
          inputMode={opts.numeric ? "numeric" : undefined}
          autoComplete="off"
          value={v[key]}
          onChange={(e) => set(key, e.target.value)}
          {...describedBy(id, shown[key], opts.help)}
        />
      </Field>
    );
  };

  const tpl = TRUNK_TEMPLATES.find((x) => x.id === template);
  const passwordHelp = trunk?.has_password
    ? t("trunks.form.passwordKeep")
    : v.type === "ip"
      ? t("trunks.form.optional")
      : undefined;

  const input = {
    name: text("name", { help: t("trunks.form.nameHelp") }),
    label: text("label", { ltr: false }),
    host: text("host", { help: t("trunks.form.hostHelp") }),
    port: text("port", { numeric: true }),
    username: text("username", { help: v.type === "ip" ? t("trunks.form.optional") : undefined }),
    caller_id: text("caller_id", { help: t("trunks.form.callerIdHelp") }),
    max_channels: text("max_channels", { numeric: true, help: t("trunks.form.maxChannelsHelp") }),
    auth_username: text("auth_username", { help: t("trunks.form.authUserHelp") }),
    from_user: text("from_user"),
    from_domain: text("from_domain"),
  };
  const passwordAria = describedBy("trunk-password", shown.password, passwordHelp);

  return (
    <FormPanel
      title={editing ? t("trunks.editTitle", { name: isolate(trunk.name) }) : t("trunks.createTitle")}
      initial={trunk?.label.trim().charAt(0)}
      values={{ ...v, removePassword }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={TRUNK_ERRORS} />}
      {!editing && (
        <Field id="trunk-template" label={t("trunks.templates.label")} help={tpl ? t(tpl.note) : undefined}>
          <select
            id="trunk-template"
            className={inputClass}
            value={template}
            onChange={(e) => applyTemplate(e.target.value)}
            aria-describedby="trunk-template-help"
          >
            {TRUNK_TEMPLATES.map((x) => (
              <option key={x.id} value={x.id}>
                {t(`trunks.templates.${x.id}`)}
              </option>
            ))}
          </select>
        </Field>
      )}
      <div className={fields}>
        {!editing && input.name}
        {input.label}
      </div>
      <FormGroup title={t("trunks.group.connection")}>
        <fieldset>
          <legend className="text-sm font-medium">{t("trunks.field.type")}</legend>
          <div className="mt-1 flex flex-wrap gap-4">
            {TRUNK_TYPES.map((type) => (
              <label key={type} className="flex items-center gap-2">
                <input type="radio" name="trunk-type" checked={v.type === type} onChange={() => set("type", type)} />
                <span>{t(`trunks.type.${type}`)}</span>
              </label>
            ))}
          </div>
          <p className="text-[0.8125rem] text-muted">{t(`trunks.typeHelp.${v.type}`)}</p>
        </fieldset>
        <div className={fields}>
          {input.host}
          {input.port}
          {input.username}
          <Field
            id="trunk-password"
            label={t("trunks.field.password")}
            error={shown.password}
            help={passwordHelp}
          >
            <input
              id="trunk-password"
              type="password"
              className={inputClass}
              dir="ltr"
              autoComplete="new-password"
              value={v.password}
              disabled={removePassword}
              onChange={(e) => set("password", e.target.value)}
              {...passwordAria}
            />
          </Field>
        </div>
        {trunk?.has_password && v.type === "ip" && (
          <Switch
            id="trunk-remove-password"
            label={t("trunks.form.removePassword")}
            checked={removePassword}
            onChange={setRemovePassword}
          />
        )}
      </FormGroup>
      <FormGroup title={t("extensions.panel.calls")}>
        <div className={fields}>
          {input.caller_id}
          {input.max_channels}
        </div>
        <fieldset>
          <legend className="text-sm font-medium">{t("trunks.field.codecs")}</legend>
          <div className="mt-1 flex flex-wrap gap-4" dir="ltr">
            {CODECS.map((codec) => (
              <label key={codec} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={v.codecs.includes(codec)}
                  onChange={(e) =>
                    set(
                      "codecs",
                      e.target.checked
                        ? CODECS.filter((c) => c === codec || v.codecs.includes(c))
                        : v.codecs.filter((c) => c !== codec),
                    )
                  }
                />
                <span>{codec}</span>
              </label>
            ))}
          </div>
          {shown.codecs && <span className="text-sm text-bad">{t(shown.codecs)}</span>}
        </fieldset>
      </FormGroup>
      <FormGroup title={t("trunks.group.more")}>
        <button type="button" className={btn.small} onClick={() => setAdvanced(!advanced)} aria-expanded={advanced}>
          {advanced ? t("trunks.form.hideAdvanced") : t("trunks.form.showAdvanced")}
        </button>
        {advanced && (
          <div className={fields}>
            <div className={wide}>{input.auth_username}</div>
            {input.from_user}
            {input.from_domain}
          </div>
        )}
      </FormGroup>
      <FormGroup title={t("trunks.status")}>
        <Switch id="trunk-enabled" label={t("trunks.field.enabled")} checked={v.enabled} onChange={(on) => set("enabled", on)} />
      </FormGroup>
    </FormPanel>
  );
}

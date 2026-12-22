import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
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
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field } from "../../components/Form";
import { TRUNK_TEMPLATES } from "./templates";

const orNull = (v: string) => (v.trim() ? v.trim() : null);

/** Create (no `trunk`) or edit a trunk. */
export function TrunkFormDialog({ trunk, onClose }: { trunk?: Trunk; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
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

  function onSubmit(e: FormEvent) {
    e.preventDefault();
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

  const fields = {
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
    <Dialog title={editing ? t("trunks.editTitle", { name: trunk.name }) : t("trunks.createTitle")} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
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
        {!editing && fields.name}
        {fields.label}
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
          <p className="text-sm text-slate-500">{t(`trunks.typeHelp.${v.type}`)}</p>
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2">{fields.host}</div>
          {fields.port}
        </div>
        {fields.username}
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
        {trunk?.has_password && v.type === "ip" && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={removePassword} onChange={(e) => setRemovePassword(e.target.checked)} />
            <span>{t("trunks.form.removePassword")}</span>
          </label>
        )}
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
          {shown.codecs && <span className="text-sm text-red-700 dark:text-red-400">{t(shown.codecs)}</span>}
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-2">
          {fields.caller_id}
          {fields.max_channels}
        </div>
        <button type="button" className={btn.small} onClick={() => setAdvanced(!advanced)} aria-expanded={advanced}>
          {advanced ? t("trunks.form.hideAdvanced") : t("trunks.form.showAdvanced")}
        </button>
        {advanced && (
          <div className="space-y-4">
            {fields.auth_username}
            {fields.from_user}
            {fields.from_domain}
          </div>
        )}
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={v.enabled} onChange={(e) => set("enabled", e.target.checked)} />
          <span>{t("trunks.field.enabled")}</span>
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

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import type { Extension } from "../../api/extensions";
import { cleanDid, type InboundRoute, inboundApi, TRUNK_ERRORS, validateInbound } from "../../api/trunks";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field } from "../../components/Form";

/** Create (no `route`) or edit an inbound route. */
export function InboundRouteDialog({
  route,
  extensions,
  onClose,
}: {
  route?: InboundRoute;
  extensions: Extension[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!route;
  const [did, setDid] = useState("");
  const [label, setLabel] = useState(route?.label ?? "");
  const [extension, setExtension] = useState(route?.extension ?? extensions[0]?.number ?? "");
  const [enabled, setEnabled] = useState(route?.enabled ?? true);
  const [touched, setTouched] = useState(false);
  const errors = validateInbound({ did: editing ? undefined : did, label, extension });
  const shown = touched ? errors : {};

  const save = useMutation({
    mutationFn: async () => {
      const body = { label: label.trim(), extension, enabled };
      if (route) await inboundApi.update(route.did, body);
      else await inboundApi.create({ ...body, did: cleanDid(did) });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["routes"] });
      onClose();
    },
  });

  const aria = {
    did: describedBy("inbound-did", shown.did, true),
    label: describedBy("inbound-label", shown.label),
    extension: describedBy("inbound-extension", shown.extension),
  };

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  return (
    <Dialog title={editing ? t("inbound.editTitle", { did: route.did }) : t("inbound.createTitle")} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && <ErrorAlert error={save.error} known={TRUNK_ERRORS} />}
        {!editing && (
          <Field id="inbound-did" label={t("inbound.field.did")} error={shown.did} help={t("inbound.form.didHelp")}>
            <input
              id="inbound-did"
              className={inputClass}
              dir="ltr"
              inputMode="tel"
              value={did}
              onChange={(e) => setDid(e.target.value)}
              {...aria.did}
            />
          </Field>
        )}
        <Field id="inbound-label" label={t("trunks.field.label")} error={shown.label}>
          <input
            id="inbound-label"
            className={inputClass}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            {...aria.label}
          />
        </Field>
        <Field id="inbound-extension" label={t("inbound.field.extension")} error={shown.extension}>
          <select
            id="inbound-extension"
            className={inputClass}
            value={extension}
            onChange={(e) => setExtension(e.target.value)}
            {...aria.extension}
          >
            {extensions.map((x) => (
              <option key={x.number} value={x.number}>
                {`${x.number} · ${x.display_name}`}
              </option>
            ))}
          </select>
        </Field>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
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

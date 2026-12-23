import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import type { Extension } from "../../api/extensions";
import { cleanDest, type Destination, type Menu, type Schedule } from "../../api/ivr";
import { cleanDid, type InboundRoute, inboundApi, TRUNK_ERRORS, validateInbound } from "../../api/trunks";
import { DestinationPicker } from "../../components/DestinationPicker";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field } from "../../components/Form";

/** Create (no `route`) or edit an inbound route. */
export function InboundRouteDialog({
  route,
  extensions,
  menus,
  schedules,
  onClose,
}: {
  route?: InboundRoute;
  extensions: Extension[];
  menus: Menu[];
  schedules: Schedule[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!route;
  const first: Destination = extensions[0]
    ? { type: "extension", target: extensions[0].number }
    : menus[0]
      ? { type: "menu", target: menus[0].number }
      : { type: "hangup" };
  const [did, setDid] = useState("");
  const [label, setLabel] = useState(route?.label ?? "");
  const [destination, setDestination] = useState<Destination>(route?.destination ?? first);
  const [schedule, setSchedule] = useState(route?.schedule_id == null ? "" : String(route.schedule_id));
  const [closed, setClosed] = useState<Destination>(route?.closed_destination ?? { type: "hangup" });
  const [enabled, setEnabled] = useState(route?.enabled ?? true);
  const [touched, setTouched] = useState(false);
  const errors = validateInbound({ did: editing ? undefined : did, label, destination, schedule, closed });
  const shown = touched ? errors : {};
  const lists = { extensions, menus };

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        label: label.trim(),
        destination: cleanDest(destination),
        schedule_id: schedule ? Number(schedule) : null,
        closed_destination: schedule ? cleanDest(closed) : null,
        enabled,
      };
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
    schedule: describedBy("inbound-schedule", undefined, true),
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
        <DestinationPicker
          id="inbound-destination"
          label={t("inbound.field.destination")}
          value={destination}
          onChange={setDestination}
          error={shown.destination}
          {...lists}
        />
        <Field id="inbound-schedule" label={t("inbound.field.schedule")} help={t("inbound.form.scheduleHelp")}>
          <select
            id="inbound-schedule"
            className={inputClass}
            value={schedule}
            onChange={(e) => setSchedule(e.target.value)}
            {...aria.schedule}
          >
            <option value="">{t("inbound.form.alwaysOpen")}</option>
            {schedules.map((s) => (
              <option key={s.id} value={String(s.id)}>
                {s.name}
              </option>
            ))}
          </select>
        </Field>
        {schedule && (
          <DestinationPicker
            id="inbound-closed"
            label={t("inbound.field.closed")}
            value={closed}
            onChange={setClosed}
            error={shown.closed}
            {...lists}
          />
        )}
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

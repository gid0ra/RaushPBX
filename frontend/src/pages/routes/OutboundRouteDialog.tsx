import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type OutboundRoute,
  outboundApi,
  type Pattern,
  PATTERN_FIELDS,
  type Trunk,
  TRUNK_ERRORS,
  validateRoute,
} from "../../api/trunks";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { describedBy, ErrorAlert, Field } from "../../components/Form";

const EMPTY_PATTERN: Pattern = { prefix: "9", match: "X.", prepend: "" };
const small = "block w-full rounded-md border border-slate-300 bg-white px-2 py-1 font-mono dark:border-slate-600 dark:bg-slate-900";

/** Create (no `route`) or edit an outbound route. */
export function OutboundRouteDialog({
  route,
  trunks,
  onClose,
}: {
  route?: OutboundRoute;
  trunks: Trunk[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!route;
  const [name, setName] = useState("");
  const [label, setLabel] = useState(route?.label ?? "");
  const [position, setPosition] = useState(String(route?.position ?? 100));
  const [patterns, setPatterns] = useState<Pattern[]>(route?.patterns ?? [EMPTY_PATTERN]);
  const [chosen, setChosen] = useState<string[]>(route?.trunks ?? (trunks[0] ? [trunks[0].name] : []));
  const [enabled, setEnabled] = useState(route?.enabled ?? true);
  const [touched, setTouched] = useState(false);

  const errors = validateRoute({ name: editing ? undefined : name, label, position, patterns, trunks: chosen });
  const shown = touched ? errors : {};
  const labelOf = (n: string) => trunks.find((x) => x.name === n)?.label ?? n;

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        label: label.trim(),
        position: Number(position),
        patterns: patterns.map((p) => ({ prefix: p.prefix.trim(), match: p.match.trim(), prepend: p.prepend.trim() })),
        trunks: chosen,
        enabled,
      };
      if (route) await outboundApi.update(route.name, body);
      else await outboundApi.create({ ...body, name: name.trim() });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["routes"] });
      onClose();
    },
  });

  const aria = {
    name: describedBy("route-name", shown.name, true),
    label: describedBy("route-label", shown.label),
    position: describedBy("route-position", shown.position, true),
  };

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  const setPattern = (i: number, key: keyof Pattern, value: string) =>
    setPatterns(patterns.map((p, j) => (j === i ? { ...p, [key]: value } : p)));
  const move = (i: number, d: -1 | 1) => {
    const next = [...chosen];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    setChosen(next);
  };
  const available = trunks.filter((x) => !chosen.includes(x.name));

  return (
    <Dialog title={editing ? t("routes.editTitle", { name: route.label }) : t("routes.createTitle")} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && <ErrorAlert error={save.error} known={TRUNK_ERRORS} />}
        {!editing && (
          <Field id="route-name" label={t("trunks.field.name")} error={shown.name} help={t("trunks.form.nameHelp")}>
            <input
              id="route-name"
              className={inputClass}
              dir="ltr"
              value={name}
              onChange={(e) => setName(e.target.value)}
              {...aria.name}
            />
          </Field>
        )}
        <Field id="route-label" label={t("trunks.field.label")} error={shown.label}>
          <input
            id="route-label"
            className={inputClass}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            {...aria.label}
          />
        </Field>
        <Field id="route-position" label={t("routes.field.position")} error={shown.position} help={t("routes.form.positionHelp")}>
          <input
            id="route-position"
            className={inputClass}
            dir="ltr"
            inputMode="numeric"
            value={position}
            onChange={(e) => setPosition(e.target.value)}
            {...aria.position}
          />
        </Field>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t("routes.field.patterns")}</legend>
          <p className="text-sm text-slate-500">{t("routes.form.patternsHelp")}</p>
          <div className="grid grid-cols-[1fr_1fr_1fr_auto] gap-2 text-xs text-slate-500">
            <span>{t("routes.field.prefix")}</span>
            <span>{t("routes.field.match")}</span>
            <span>{t("routes.field.prepend")}</span>
            <span />
          </div>
          {patterns.map((p, i) => (
            <div key={i} className="space-y-1">
              <div className="grid grid-cols-[1fr_1fr_1fr_auto] gap-2" dir="ltr">
                {PATTERN_FIELDS.map((key) => (
                  <input
                    key={key}
                    aria-label={`${t(`routes.field.${key}`)} ${i + 1}`}
                    className={small}
                    value={p[key]}
                    onChange={(e) => setPattern(i, key, e.target.value)}
                    aria-invalid={!!shown[`pattern-${i}`]}
                  />
                ))}
                <button
                  type="button"
                  className={btn.small}
                  disabled={patterns.length === 1}
                  onClick={() => setPatterns(patterns.filter((_, j) => j !== i))}
                  aria-label={t("routes.form.removePattern", { n: i + 1 })}
                >
                  ×
                </button>
              </div>
              {shown[`pattern-${i}`] && (
                <span className="text-sm text-red-700 dark:text-red-400">{t(shown[`pattern-${i}`])}</span>
              )}
            </div>
          ))}
          {patterns.length < 20 && (
            <button type="button" className={btn.small} onClick={() => setPatterns([...patterns, { ...EMPTY_PATTERN, prefix: "" }])}>
              {t("routes.form.addPattern")}
            </button>
          )}
        </fieldset>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t("routes.field.trunks")}</legend>
          <p className="text-sm text-slate-500">{t("routes.form.trunksHelp")}</p>
          <ol className="space-y-1">
            {chosen.map((n, i) => (
              <li key={n} className="flex items-center gap-2 rounded border border-slate-200 px-2 py-1 dark:border-slate-700">
                <span className="w-5 text-slate-500">{i + 1}</span>
                <span className="me-auto">{labelOf(n)}</span>
                <button type="button" className={btn.small} disabled={i === 0} onClick={() => move(i, -1)} aria-label={t("routes.form.moveUp", { name: labelOf(n) })}>
                  ↑
                </button>
                <button type="button" className={btn.small} disabled={i === chosen.length - 1} onClick={() => move(i, 1)} aria-label={t("routes.form.moveDown", { name: labelOf(n) })}>
                  ↓
                </button>
                <button type="button" className={btn.small} onClick={() => setChosen(chosen.filter((x) => x !== n))} aria-label={t("routes.form.removeTrunk", { name: labelOf(n) })}>
                  ×
                </button>
              </li>
            ))}
          </ol>
          {available.length > 0 && chosen.length < 10 && (
            <select
              aria-label={t("routes.form.addTrunk")}
              className={inputClass}
              value=""
              onChange={(e) => e.target.value && setChosen([...chosen, e.target.value])}
            >
              <option value="">{t("routes.form.addTrunk")}</option>
              {available.map((x) => (
                <option key={x.name} value={x.name}>
                  {x.label}
                </option>
              ))}
            </select>
          )}
          {shown.trunks && <span className="text-sm text-red-700 dark:text-red-400">{t(shown.trunks)}</span>}
        </fieldset>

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

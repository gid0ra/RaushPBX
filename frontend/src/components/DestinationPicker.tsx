import { useTranslation } from "react-i18next";

import type { Extension } from "../api/extensions";
import type { Destination, DestType, Menu } from "../api/ivr";
import { inputClass } from "./Dialog";

type Lists = { extensions: Extension[]; menus: Pick<Menu, "number" | "name">[] };

/** Text for a destination, e.g. "Extension 1001 · Reception". */
export function useDestLabel({ extensions, menus }: Lists) {
  const { t } = useTranslation();
  return (d: Destination | null | undefined): string => {
    if (!d) return "";
    if (d.type === "extension") {
      const e = extensions.find((x) => x.number === d.target);
      return t("destination.extensionIs", { target: e ? `${d.target} · ${e.display_name}` : d.target });
    }
    if (d.type === "menu") {
      const m = menus.find((x) => x.number === d.target);
      return t("destination.menuIs", { target: m ? `${d.target} · ${m.name}` : d.target });
    }
    return t(`destination.type.${d.type}`);
  };
}

/** Type (extension / menu / hang up / repeat) and, for the first two, which one. */
export function DestinationPicker({
  id,
  label,
  value,
  onChange,
  extensions,
  menus,
  allowRepeat = false,
  error,
  disabled = false,
}: Lists & {
  id: string;
  label: string;
  value: Destination;
  onChange: (d: Destination) => void;
  allowRepeat?: boolean;
  /** Translation key of the error. */
  error?: string;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const types: DestType[] = ["extension", "menu", "hangup", ...(allowRepeat ? (["repeat"] as const) : [])];
  const targets =
    value.type === "extension"
      ? extensions.map((x) => ({ value: x.number, text: `${x.number} · ${x.display_name}` }))
      : value.type === "menu"
        ? menus.map((x) => ({ value: x.number, text: `${x.number} · ${x.name}` }))
        : [];
  // A target that is no longer listed still shows, so the select never lies.
  if (value.target && (value.type === "extension" || value.type === "menu") && !targets.some((x) => x.value === value.target)) {
    targets.push({ value: value.target, text: `${value.target} · ?` });
  }

  function setType(type: DestType) {
    if (type === "extension") onChange({ type, target: extensions[0]?.number ?? "" });
    else if (type === "menu") onChange({ type, target: menus[0]?.number ?? "" });
    else onChange({ type });
  }

  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <div className="mt-1 flex flex-wrap gap-2">
        <select
          id={id}
          className={`${inputClass} mt-0 w-auto flex-1`}
          value={value.type}
          disabled={disabled}
          aria-invalid={!!error}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => setType(e.target.value as DestType)}
        >
          {types.map((x) => (
            <option key={x} value={x}>
              {t(`destination.type.${x}`)}
            </option>
          ))}
        </select>
        {(value.type === "extension" || value.type === "menu") && (
          <select
            aria-label={t(`destination.which.${value.type}`, { label })}
            className={`${inputClass} mt-0 w-auto flex-1`}
            value={value.target ?? ""}
            disabled={disabled}
            onChange={(e) => onChange({ type: value.type, target: e.target.value })}
          >
            {targets.length === 0 && <option value="">{t(`destination.none.${value.type}`)}</option>}
            {targets.map((x) => (
              <option key={x.value} value={x.value}>
                {x.text}
              </option>
            ))}
          </select>
        )}
      </div>
      {error && (
        <span id={`${id}-error`} className="text-sm text-red-700 dark:text-red-400">
          {t(error)}
        </span>
      )}
    </div>
  );
}

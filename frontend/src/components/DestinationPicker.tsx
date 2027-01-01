import { useTranslation } from "react-i18next";

import { type Destination, type DestType, hasTarget, type TargetType } from "../api/ivr";
import { type ExtensionName, type NumberName, useNameList } from "../api/names";
import { inputClass } from "./Dialog";

type Lists = { extensions: ExtensionName[]; menus: NumberName[] };

/** Ring groups and queues for destination choices. */
export function useGroupsAndQueues(): { groups: NumberName[]; queues: NumberName[] } {
  const groups = useNameList("groups");
  const queues = useNameList("queues");
  return { groups: groups.data ?? [], queues: queues.data ?? [] };
}

function choices(type: TargetType, { extensions, menus }: Lists, more: { groups: NumberName[]; queues: NumberName[] }) {
  if (type === "extension" || type === "voicemail") {
    return extensions
      .filter((x) => type === "extension" || x.voicemail)
      .map((x) => ({ value: x.number, text: `${x.number} · ${x.display_name}` }));
  }
  const list = type === "menu" ? menus : type === "group" ? more.groups : more.queues;
  return list.map((x) => ({ value: x.number, text: `${x.number} · ${x.name}` }));
}

/** Text for a destination, e.g. "Extension 1001 · Reception". */
export function useDestLabel(lists: Lists) {
  const { t } = useTranslation();
  const more = useGroupsAndQueues();
  return (d: Destination | null | undefined): string => {
    if (!d) return "";
    if (hasTarget(d.type)) {
      const found = choices(d.type, lists, more).find((x) => x.value === d.target);
      return t(`destination.${d.type}Is`, { target: found ? found.text : d.target });
    }
    return t(`destination.type.${d.type}`);
  };
}

/** Type (extension / menu / ring group / queue / voicemail / hang up / repeat) and, when it
 * has one, which one. */
export function DestinationPicker({
  id,
  label,
  value,
  onChange,
  extensions,
  menus,
  allowRepeat = false,
  error,
  help,
  disabled = false,
}: Lists & {
  id: string;
  label: string;
  value: Destination;
  onChange: (d: Destination) => void;
  allowRepeat?: boolean;
  /** Translation key of the error. */
  error?: string;
  help?: string;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const more = useGroupsAndQueues();
  const lists = { extensions, menus };
  const types: DestType[] = [
    "extension",
    "menu",
    "group",
    "queue",
    "voicemail",
    "hangup",
    ...(allowRepeat ? (["repeat"] as const) : []),
  ];
  const targets = hasTarget(value.type) ? choices(value.type, lists, more) : [];
  // A target that is no longer listed still shows, so the select never lies.
  if (value.target && hasTarget(value.type) && !targets.some((x) => x.value === value.target)) {
    targets.push({ value: value.target, text: `${value.target} · ?` });
  }

  function setType(type: DestType) {
    if (hasTarget(type)) onChange({ type, target: choices(type, lists, more)[0]?.value ?? "" });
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
          aria-describedby={error ? `${id}-error` : help ? `${id}-help` : undefined}
          onChange={(e) => setType(e.target.value as DestType)}
        >
          {types.map((x) => (
            <option key={x} value={x}>
              {t(`destination.type.${x}`)}
            </option>
          ))}
        </select>
        {hasTarget(value.type) && (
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
        <span id={`${id}-error`} className="mt-1 block text-[0.8125rem] text-bad">
          {t(error)}
        </span>
      )}
      {help && !error && (
        <span id={`${id}-help`} className="mt-1 block text-[0.8125rem] text-muted">
          {help}
        </span>
      )}
    </div>
  );
}

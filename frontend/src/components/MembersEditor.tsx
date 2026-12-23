import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { Extension } from "../api/extensions";
import { MAX_MEMBERS } from "../api/queues";
import { btn, inputClass } from "./Dialog";

const UP = "↑";
const DOWN = "↓";

/** An ordered list of extensions: add, remove and move up or down. */
export function MembersEditor({
  id,
  label,
  help,
  members,
  extensions,
  onChange,
  error,
}: {
  id: string;
  label: string;
  help: string;
  members: string[];
  extensions: Extension[];
  onChange: (members: string[]) => void;
  /** Translation key of the error. */
  error?: string;
}) {
  const { t, i18n } = useTranslation();
  const free = extensions.filter((e) => !members.includes(e.number));
  const [pick, setPick] = useState("");
  const chosen = free.some((e) => e.number === pick) ? pick : (free[0]?.number ?? "");
  const nameOf = (n: string) => extensions.find((e) => e.number === n)?.display_name ?? "?";
  const move = (i: number, by: number) => {
    const next = [...members];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    onChange(next);
  };
  const full = members.length >= MAX_MEMBERS;
  const describe = error ? `${id}-error` : `${id}-help`;

  return (
    <fieldset className="space-y-2 rounded-md border border-slate-200 p-3 dark:border-slate-700" aria-describedby={describe}>
      <legend className="px-1 text-sm font-medium">{label}</legend>
      {members.length === 0 ? (
        <p className="text-sm text-slate-500">{t("members.none")}</p>
      ) : (
        <ol className="space-y-1" data-testid={`${id}-list`}>
          {members.map((m, i) => (
            <li key={m} className="flex flex-wrap items-center gap-2 text-sm" data-testid={`${id}-${m}`}>
              <span className="w-6 text-end text-slate-500">{(i + 1).toLocaleString(i18n.language)}.</span>
              <span className="font-mono" dir="ltr">
                {m}
              </span>
              <span className="me-auto">{nameOf(m)}</span>
              <button
                type="button"
                className={btn.small}
                disabled={i === 0}
                aria-label={t("members.moveUp", { number: m })}
                onClick={() => move(i, -1)}
              >
                {UP}
              </button>
              <button
                type="button"
                className={btn.small}
                disabled={i === members.length - 1}
                aria-label={t("members.moveDown", { number: m })}
                onClick={() => move(i, 1)}
              >
                {DOWN}
              </button>
              <button
                type="button"
                className={btn.small}
                aria-label={t("members.remove", { number: m })}
                onClick={() => onChange(members.filter((x) => x !== m))}
              >
                {t("common.remove")}
              </button>
            </li>
          ))}
        </ol>
      )}
      {free.length > 0 && !full && (
        <div className="flex flex-wrap gap-2">
          <select
            id={`${id}-add`}
            aria-label={t("members.addLabel")}
            className={`${inputClass} mt-0 w-auto flex-1`}
            value={chosen}
            onChange={(e) => setPick(e.target.value)}
          >
            {free.map((e) => (
              <option key={e.number} value={e.number}>
                {`${e.number} · ${e.display_name}`}
              </option>
            ))}
          </select>
          <button type="button" className={btn.small} onClick={() => chosen && onChange([...members, chosen])}>
            {t("members.add")}
          </button>
        </div>
      )}
      {error ? (
        <span id={`${id}-error`} className="block text-sm text-red-700 dark:text-red-400">
          {t(error)}
        </span>
      ) : (
        <span id={`${id}-help`} className="block text-sm text-slate-500">
          {help}
        </span>
      )}
    </fieldset>
  );
}

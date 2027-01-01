import { useTranslation } from "react-i18next";

import { RECORDING_RULES, type RecordingRule as Rule } from "../api/recordings";
import { inputClass } from "./Dialog";
import { Field } from "./Form";

/** Recording of the calls of one extension or queue. */
export function RecordingRule({ id, value, onChange }: { id: string; value: Rule; onChange: (rule: Rule) => void }) {
  const { t } = useTranslation();
  return (
    <Field id={id} label={t("recordings.rule")} help={t(`recordings.ruleHelp.${value}`)}>
      <select
        id={id}
        className={inputClass}
        value={value}
        onChange={(e) => onChange(e.target.value as Rule)}
        aria-describedby={`${id}-help`}
      >
        {RECORDING_RULES.map((rule) => (
          <option key={rule} value={rule}>
            {t(`recordings.rule.${rule}`)}
          </option>
        ))}
      </select>
    </Field>
  );
}

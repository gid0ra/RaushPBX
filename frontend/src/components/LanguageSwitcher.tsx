import { useTranslation } from "react-i18next";

import { LANGUAGES } from "../i18n";
import { Segments } from "./Segments";

/** More languages than this do not fit side by side. */
const SIDE_BY_SIDE = 3;

export function LanguageSwitcher({ languages = LANGUAGES }: { languages?: readonly { code: string }[] }) {
  const { t, i18n } = useTranslation();
  const change = (code: string) => void i18n.changeLanguage(code);
  if (languages.length <= SIDE_BY_SIDE)
    return (
      <Segments
        label={t("language.label")}
        options={languages.map((l) => ({ value: l.code, label: t(`language.${l.code}`), lang: l.code }))}
        value={i18n.language}
        onChange={change}
      />
    );
  return (
    <select
      aria-label={t("language.label")}
      className="min-h-11 w-full rounded-md border border-ctl bg-panel px-2 lg:min-h-9"
      value={i18n.language}
      onChange={(e) => change(e.target.value)}
    >
      {languages.map((l) => (
        <option key={l.code} value={l.code} lang={l.code}>
          {t(`language.${l.code}`)}
        </option>
      ))}
    </select>
  );
}

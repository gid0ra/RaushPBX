import { useTranslation } from "react-i18next";

import { LANGUAGES } from "../i18n";

export function LanguageSwitcher() {
  const { t, i18n } = useTranslation();
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="sr-only">{t("language.label")}</span>
      <select
        aria-label={t("language.label")}
        className="min-h-11 rounded-md border border-ctl bg-panel px-2 lg:min-h-9"
        value={i18n.language}
        onChange={(e) => void i18n.changeLanguage(e.target.value)}
      >
        {LANGUAGES.map((l) => (
          <option key={l.code} value={l.code} lang={l.code}>
            {t(`language.${l.code}`)}
          </option>
        ))}
      </select>
    </label>
  );
}

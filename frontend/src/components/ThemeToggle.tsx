import { useTranslation } from "react-i18next";

import { THEMES, useTheme } from "../theme";

export function ThemeToggle() {
  const { t } = useTranslation();
  const [theme, setTheme] = useTheme();
  return (
    <div
      role="radiogroup"
      aria-label={t("theme.label")}
      className="flex overflow-hidden rounded-md border border-slate-300 text-sm dark:border-slate-600"
    >
      {THEMES.map((name) => (
        <button
          key={name}
          type="button"
          role="radio"
          aria-checked={theme === name}
          onClick={() => setTheme(name)}
          className={
            theme === name
              ? "bg-teal-700 px-3 py-1 text-white"
              : "px-3 py-1 hover:bg-slate-100 dark:hover:bg-slate-700"
          }
        >
          {t(`theme.${name}`)}
        </button>
      ))}
    </div>
  );
}

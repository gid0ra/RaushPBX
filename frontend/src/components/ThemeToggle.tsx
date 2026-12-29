import { useTranslation } from "react-i18next";

import { THEMES, useTheme } from "../theme";

export function ThemeToggle() {
  const { t } = useTranslation();
  const [theme, setTheme] = useTheme();
  return (
    <div
      role="radiogroup"
      aria-label={t("theme.label")}
      className="flex min-h-11 overflow-hidden rounded-md lg:min-h-9 border border-ctl text-sm"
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
              ? "bg-accent px-3 text-on-accent"
              : "px-3 hover:bg-key"
          }
        >
          {t(`theme.${name}`)}
        </button>
      ))}
    </div>
  );
}

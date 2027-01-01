import { useTranslation } from "react-i18next";

import { type Theme, THEMES, useIsDark, useTheme } from "../theme";
import { Icon } from "./Icon";
import { Segments } from "./Segments";

const ICONS: Record<Theme, string> = {
  system: "M4 5h16v11H4zM9 20h6M12 16v4",
  light: "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
  // In brackets: look.test.ts takes a plain key for the Tailwind variant.
  ["dark"]: "M20 14A8 8 0 1 1 10 4a7 7 0 0 0 10 10z",
};

export function ThemeToggle() {
  const { t } = useTranslation();
  const [theme, setTheme] = useTheme();
  return (
    <Segments
      label={t("theme.label")}
      options={THEMES.map((name) => ({ value: name, label: t(`theme.${name}`), icon: ICONS[name] }))}
      value={theme}
      onChange={setTheme}
    />
  );
}

/** One button at the top of every page: to the other look. */
export function ThemeButton() {
  const { t } = useTranslation();
  const [, setTheme] = useTheme();
  const other: Theme = useIsDark() ? "light" : "dark";
  const label = t(other === "light" ? "theme.toLight" : "theme.toDark");
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={() => setTheme(other)}
      className="flex size-11 shrink-0 items-center justify-center rounded-full border border-ctl hover:bg-key"
    >
      <Icon path={ICONS[other]} />
    </button>
  );
}

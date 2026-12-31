import i18n from "i18next";
import { useEffect } from "react";
import { initReactI18next } from "react-i18next";

import en from "../locales/en.json";
import fa from "../locales/fa.json";

export const LANGUAGES = [
  { code: "en", dir: "ltr" },
  { code: "fa", dir: "rtl" },
] as const;
export type Language = (typeof LANGUAGES)[number]["code"];

const STORAGE_KEY = "rpbx.lang";
const DEFAULT_LANGUAGE: Language = "en";

function isLanguage(value: string | null): value is Language {
  return LANGUAGES.some((l) => l.code === value);
}

/** Start in the device's language, unless one was chosen in this browser. */
export function useDeviceLanguage(code: string | null | undefined): void {
  useEffect(() => {
    if (code && isLanguage(code) && !localStorage.getItem(STORAGE_KEY)) void i18n.changeLanguage(code);
  }, [code]);
}

let installationName = "";

/** The title of the browser tab: the name of the installation first, so that tabs can be told apart. */
export function pageTitle(): string {
  const app = i18n.t("app.name");
  return installationName ? `${installationName} · ${app}` : app;
}

export function useInstallationName(name: string): void {
  useEffect(() => {
    const before = pageTitle();
    installationName = name;
    // A report has a title of its own while it is open.
    if (document.title === before || document.title === "RaushPBX") document.title = pageTitle();
  }, [name]);
}

/** Set <html lang dir> so the whole layout (and logical CSS properties) follows the language. */
export function applyDocumentLanguage(code: string): void {
  const lang = LANGUAGES.find((l) => l.code === code) ?? LANGUAGES[0];
  document.documentElement.lang = lang.code;
  document.documentElement.dir = lang.dir;
}

export function initI18n(): typeof i18n {
  const saved = localStorage.getItem(STORAGE_KEY);
  const lng = isLanguage(saved) ? saved : DEFAULT_LANGUAGE;
  if (!i18n.isInitialized) {
    void i18n.use(initReactI18next).init({
      resources: { en: { translation: en }, fa: { translation: fa } },
      lng,
      fallbackLng: DEFAULT_LANGUAGE,
      keySeparator: false, // keys are flat: "dashboard.title"
      interpolation: { escapeValue: false }, // React escapes
      returnNull: false,
    });
    i18n.on("languageChanged", (code) => {
      applyDocumentLanguage(code);
      if (isLanguage(code)) localStorage.setItem(STORAGE_KEY, code);
      document.title = pageTitle();
    });
  }
  applyDocumentLanguage(i18n.language);
  return i18n;
}

export default i18n;

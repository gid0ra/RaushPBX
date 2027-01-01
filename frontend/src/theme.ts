import { useEffect, useSyncExternalStore } from "react";

export const THEMES = ["system", "light", "dark"] as const;
export type Theme = (typeof THEMES)[number];

const STORAGE_KEY = "rpbx.theme";

export function loadTheme(): Theme {
  const saved = localStorage.getItem(STORAGE_KEY);
  return THEMES.includes(saved as Theme) ? (saved as Theme) : "light";
}

/**
 * At the start, before the language is stored. A new browser starts light. Before version 0.10
 * nothing was stored for "follow the system": a browser that knows the language of the panel, but
 * no theme, was used then and keeps following the system.
 */
export function initTheme(): void {
  if (localStorage.getItem(STORAGE_KEY) === null)
    localStorage.setItem(STORAGE_KEY, localStorage.getItem("rpbx.lang") === null ? "light" : "system");
  applyTheme(loadTheme()); // before the first paint, so there is no light flash in dark mode
}

function prefersDark(): boolean {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}

/** Put the `dark` class on <html> when the chosen (or system) theme is dark. */
export function applyTheme(theme: Theme): void {
  const dark = theme === "dark" || (theme === "system" && prefersDark());
  document.documentElement.classList.toggle("dark", dark);
  document.documentElement.style.colorScheme = dark ? "dark" : "light";
}

// The user menu and the button at the top of the page show the same choice.
const listeners = new Set<() => void>();
function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

function setTheme(next: Theme): void {
  localStorage.setItem(STORAGE_KEY, next);
  listeners.forEach((listener) => listener());
}

export function useTheme(): [Theme, (theme: Theme) => void] {
  const theme = useSyncExternalStore(subscribe, loadTheme);

  useEffect(() => {
    applyTheme(theme);
    if (theme !== "system" || !window.matchMedia) return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => applyTheme("system");
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, [theme]);

  return [theme, setTheme];
}

function subscribeSystem(listener: () => void) {
  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  media?.addEventListener?.("change", listener);
  return () => media?.removeEventListener?.("change", listener);
}

/** What is on the screen now, also when the theme follows the system. */
export function useIsDark(): boolean {
  const [theme] = useTheme();
  const system = useSyncExternalStore(subscribeSystem, prefersDark);
  return theme === "system" ? system : theme !== "light";
}

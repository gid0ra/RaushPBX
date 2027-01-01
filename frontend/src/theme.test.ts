import { beforeEach, describe, expect, it, vi } from "vitest";

import { initTheme, loadTheme } from "./theme";

describe("Theme at the start", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal("matchMedia", () => ({ matches: true })); // a system in dark mode
  });

  it("is light in a new browser, also on a dark system, and stays so after the language is stored", () => {
    initTheme();
    expect(document.documentElement).not.toHaveClass("dark");
    localStorage.setItem("rpbx.lang", "fa");
    initTheme();
    expect(loadTheme()).toBe("light");
  });

  it("follows the system in a browser that was used before the choice was stored", () => {
    localStorage.setItem("rpbx.lang", "fa");
    initTheme();
    expect(loadTheme()).toBe("system");
    expect(document.documentElement).toHaveClass("dark");
  });

  it.each(["light", "dark", "system"])("keeps the stored choice %s", (choice) => {
    localStorage.setItem("rpbx.theme", choice);
    localStorage.setItem("rpbx.lang", "en");
    initTheme();
    expect(loadTheme()).toBe(choice);
  });
});

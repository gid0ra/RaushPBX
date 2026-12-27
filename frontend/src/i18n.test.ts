import { act } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import en from "../locales/en.json";
import fa from "../locales/fa.json";
import i18n, { initI18n } from "./i18n";

/** The value names in a text, without their format: "{{count, number}}" -> "count". */
function names(text: string): string[] {
  return [...text.matchAll(/\{\{\s*-?\s*([\w.]+)/g)].map((m) => m[1]).sort();
}

describe("locales", () => {
  it("en and fa have the same keys and no empty values", () => {
    expect(Object.keys(fa).sort()).toEqual(Object.keys(en).sort());
    for (const value of [...Object.values(en), ...Object.values(fa)]) {
      expect(value.trim()).not.toBe("");
    }
  });

  it("en and fa use the same values in each text", () => {
    const enTexts = en as Record<string, string>;
    for (const [key, text] of Object.entries(fa as Record<string, string>)) {
      expect([key, names(text)]).toEqual([key, names(enTexts[key])]);
    }
  });

  it("shows counts in Persian digits in Persian", async () => {
    initI18n();
    await act(() => i18n.changeLanguage("fa"));
    expect(i18n.t("extensions.total", { count: 22 })).toBe("۲۲ داخلی");
    await act(() => i18n.changeLanguage("en"));
    expect(i18n.t("extensions.total", { count: 22 })).toBe("22 extensions");
  });
});

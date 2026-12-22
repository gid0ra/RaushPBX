import { describe, expect, it } from "vitest";

import en from "../locales/en.json";
import fa from "../locales/fa.json";

describe("locales", () => {
  it("en and fa have the same keys and no empty values", () => {
    expect(Object.keys(fa).sort()).toEqual(Object.keys(en).sort());
    for (const value of [...Object.values(en), ...Object.values(fa)]) {
      expect(value.trim()).not.toBe("");
    }
  });
});

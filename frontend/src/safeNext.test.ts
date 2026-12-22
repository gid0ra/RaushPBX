import { describe, expect, it } from "vitest";

import { safeNext } from "./safeNext";

const O = "http://panel.test";

describe("safeNext", () => {
  it("keeps same-site paths", () => {
    expect(safeNext("/system", O)).toBe("/system");
    expect(safeNext("/a/b?x=1#h", O)).toBe("/a/b?x=1#h");
  });

  it.each([
    null,
    "",
    "system",
    "//evil.test",
    "/\\evil.test",
    "/\\/evil.test",
    "https://evil.test/",
    "javascript:alert(1)",
    "/\t/evil.test",
    "/\n/evil.test",
  ])("rejects %j", (value) => {
    expect(safeNext(value, O)).toBe("/");
  });
});

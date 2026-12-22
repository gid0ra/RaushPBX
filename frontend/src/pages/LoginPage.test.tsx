import { describe, expect, it } from "vitest";

import { errorKey, ApiError } from "../api/client";

describe("errorKey", () => {
  it("maps known codes, network errors and unknown codes", () => {
    const known = ["auth.invalid_credentials"];
    expect(errorKey(new ApiError(401, "auth.invalid_credentials", ""), known)).toBe(
      "errors.auth.invalid_credentials",
    );
    expect(errorKey(new ApiError(0, "network", ""), known)).toBe("errors.network");
    expect(errorKey(new ApiError(500, "boom", ""), known)).toBe("errors.unknown");
    expect(errorKey(new Error("x"), known)).toBe("errors.unknown");
  });
});

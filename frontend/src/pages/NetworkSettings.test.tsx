import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi } from "../test/fakeApi";
import { validPublicAddress } from "./NetworkSettings";

function backend(detect: "ok" | "fail" = "ok") {
  let saved: string | null = null;
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: ADMIN },
    "GET /status": {
      status: 200,
      body: { asterisk: { state: "up", version: "24.0.0", started_at: null, last_reload_at: null }, extensions: { total: 0, enabled: 0, online: 0 } },
    },
    "GET /settings/network": () => ({ status: 200, body: { public_address: saved } }),
    "PUT /settings/network": (init) => {
      saved = JSON.parse(String(init?.body)).public_address;
      return { status: 200, body: { public_address: saved } };
    },
    "POST /settings/network/detect": () =>
      detect === "ok"
        ? { status: 200, body: { address: "198.51.100.9" } }
        : { status: 502, body: { error: { code: "network.detect_failed" } } },
  });
  return { calls, saved: () => saved };
}

function renderSystem() {
  window.history.pushState({}, "", "/system/network");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Network (NAT) settings", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("detects, saves and clears the public address", async () => {
    const api = backend();
    renderSystem();
    const input = await screen.findByLabelText(en["system.network.address"]);
    await userEvent.type(input, "127.0.0.1");
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    expect(screen.getByText(en["system.network.invalid"])).toBeInTheDocument();
    expect(api.calls).not.toContain("PUT /settings/network");

    await userEvent.click(screen.getByRole("button", { name: en["system.network.detect"] }));
    await waitFor(() => expect(input).toHaveValue("198.51.100.9"));
    expect(api.saved()).toBeNull(); // detecting does not save
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    expect(await screen.findByText(en["system.network.saved"])).toBeInTheDocument();
    expect(api.saved()).toBe("198.51.100.9");

    await userEvent.clear(input);
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(api.saved()).toBeNull());
  });

  it("explains when detection fails", async () => {
    backend("fail");
    renderSystem();
    await screen.findByLabelText(en["system.network.address"]);
    await userEvent.click(screen.getByRole("button", { name: en["system.network.detect"] }));
    expect(await screen.findByRole("alert")).toHaveTextContent(en["errors.network.detect_failed"]);
  });

  it("checks addresses like the API", () => {
    expect(validPublicAddress("")).toBe(true);
    expect(validPublicAddress("203.0.113.7")).toBe(true);
    for (const bad of ["127.0.0.1", "0.0.0.0", "169.254.1.1", "224.0.0.1", "1.2.3", "256.1.1.1"]) {
      expect(validPublicAddress(bad)).toBe(false);
    }
  });
});

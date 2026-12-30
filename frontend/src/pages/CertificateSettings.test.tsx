import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import type { Certificate } from "../api/certificate";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../test/fakeApi";

const LOCAL: Certificate = {
  https: true,
  own: false,
  names: ["pbx"],
  addresses: ["192.0.2.10"],
  not_after: "2028-01-15T00:00:00Z",
  fingerprint: "AA:BB",
  ca_fingerprint: "CC:DD",
  device_name: "pbx",
  device_addresses: ["192.0.2.10"],
  problems: [],
};

function open(path: string, state: Certificate, user = ADMIN) {
  let current = state;
  const bodies: unknown[] = [];
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: user },
    "GET /settings/certificate": () => ({ status: 200, body: current }),
    "POST /settings/certificate/new-ca": () => {
      current = { ...current, addresses: current.device_addresses, ca_fingerprint: "EE:FF", problems: [] };
      return { status: 200, body: current };
    },
    "PUT /settings/certificate/own": (init) => {
      const body = JSON.parse(String(init?.body));
      bodies.push(body);
      if (body.key === "wrong")
        return { status: 422, body: { error: { code: "certificate.key_mismatch" } } };
      current = { ...current, own: true, ca_fingerprint: null };
      return { status: 200, body: current };
    },
    "DELETE /settings/certificate/own": () => {
      current = { ...current, own: false, ca_fingerprint: "CC:DD" };
      return { status: 200, body: current };
    },
  });
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  return { calls, bodies };
}

const card = async () => within(await screen.findByTestId("certificate"));

describe("Certificate of the panel", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("only explains while HTTPS is off", async () => {
    open("/system/network", { ...LOCAL, https: false });
    const c = await card();
    expect(c.getByText(en["system.certificate.off"])).toBeInTheDocument();
    expect(c.queryByRole("button")).toBeNull();
  });

  it("offers a new CA after an address change, and asks first", async () => {
    const { calls } = open("/system/network", {
      ...LOCAL,
      addresses: [],
      device_addresses: ["192.0.2.20"],
      problems: ["address_changed"],
    });
    const c = await card();
    expect(c.getByRole("alert")).toHaveTextContent("192.0.2.20");
    expect(c.getByRole("link", { name: en["system.certificate.downloadCa"] })).toHaveAttribute(
      "href",
      "/api/settings/certificate/ca",
    );
    await userEvent.click(c.getByRole("button", { name: en["system.certificate.newCa"] }));
    const dialog = within(screen.getByRole("dialog"));
    expect(calls).not.toContain("POST /settings/certificate/new-ca");
    await userEvent.click(dialog.getByRole("button", { name: en["system.certificate.newCa"] }));
    expect(await c.findByText("EE:FF")).toBeInTheDocument();
    expect(c.queryByRole("alert")).toBeNull();
  });

  it("uploads an own certificate, clears the key and goes back", async () => {
    const { bodies } = open("/system/network", LOCAL);
    const c = await card();
    await userEvent.click(c.getByText(en["system.certificate.ownTitle"]));
    const upload = c.getByRole("button", { name: en["system.certificate.upload"] });
    await userEvent.click(upload);
    expect(c.getByText(en["system.certificate.ownNeeded"])).toBeInTheDocument();
    await userEvent.type(c.getByLabelText(en["system.certificate.certificate"]), "cert");
    const key = c.getByLabelText(en["system.certificate.key"]);
    await userEvent.type(key, "wrong");
    await userEvent.click(upload);
    expect(await c.findByRole("alert")).toHaveTextContent(en["errors.certificate.key_mismatch"]);
    await userEvent.clear(key);
    await userEvent.type(key, "right");
    await userEvent.click(upload);
    expect(await c.findByText(en["system.certificate.kindOwn"])).toBeInTheDocument();
    expect(key).toHaveValue("");
    expect(bodies.at(-1)).toEqual({ certificate: "cert", key: "right" });
    await userEvent.click(c.getByRole("button", { name: en["system.certificate.backToLocal"] }));
    expect(await c.findByText(en["system.certificate.kindLocal"])).toBeInTheDocument();
  });

  it("tells the admin on the dashboard, not the operator", async () => {
    open("/", { ...LOCAL, problems: ["name_changed"] });
    expect(await screen.findByTestId("certificate-notice")).toHaveTextContent(en["dashboard.certificateNotice"]);
  });

  it("does not ask for the certificate as an operator", async () => {
    const { calls } = open("/", { ...LOCAL, problems: ["name_changed"] }, OPERATOR);
    await screen.findByRole("heading", { name: en["dashboard.title"] });
    expect(calls).not.toContain("GET /settings/certificate");
    expect(screen.queryByTestId("certificate-notice")).toBeNull();
  });
});

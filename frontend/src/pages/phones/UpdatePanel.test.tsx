import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import type { Phone, PhoneUpdate, Vendor } from "../../api/phones";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const NOW = "2026-12-25T00:00:00Z";
const MAC = "001ebe123456";

function backend(me: object, vendor: Vendor, update: Partial<PhoneUpdate>, state: Phone["settings_state"] = "current") {
  const phone = { mac: MAC, vendor, model: "7940", extension: "1001", accounts: ["1001"], max_accounts: 2, label: "", firmware: "", has_link: true,
    fetched_at: NOW, fetched_ip: "192.0.2.50", web_password: null, settings_state: state,
    old_extensions: state === "old" ? ["1001"] : [], created_at: NOW, updated_at: NOW };
  let now: PhoneUpdate = { settings_state: "old", old_extensions: ["1001"], fetched_at: NOW, registered: ["1001"],
    send: "unsupported", sent_at: null, result: null, ...update };
  const sent: string[] = [];
  const ext = (n: string) => ({ number: n, display_name: `Desk ${n}`, enabled: true, call_permission: "national",
    outbound_caller_id: null, voicemail: false, created_at: NOW, updated_at: NOW });
  fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /phones": () => ({ status: 200, body: [phone] }),
    [`PUT /phones/${MAC}`]: (init) => {
      Object.assign(phone, JSON.parse(String(init?.body)), { settings_state: "old", old_extensions: ["1001"] });
      return { status: 200, body: phone };
    },
    [`GET /phones/${MAC}/update`]: () => ({ status: 200, body: now }),
    [`POST /phones/${MAC}/update`]: () => {
      sent.push("send");
      now = { ...now, sent_at: NOW, result: "waiting" };
      return { status: 200, body: now };
    },
    [`GET /phones/${MAC}/tftp`]: { status: 200, body: { server: "192.0.2.10", file_name: "SIP001EBE123456.cnf",
      open: false, expires_in: null, registration_check: null, fetched_at: null, fetched_ip: null, password_length: 12,
      password_lengths: { "1001": 12 }, missing: null } },
    "GET /extensions": { status: 200, body: { items: [ext("1001"), ext("1002")], total: 2, page: 1, page_size: 200 } },
  });
  window.history.pushState({}, "", "/phones");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  return { sent, set: (next: Partial<PhoneUpdate>) => (now = { ...now, ...next }) };
}

const openPanel = async () => {
  const row = await screen.findByTestId(`phone-${MAC}`);
  await userEvent.click(within(row).getByRole("button", { name: en["phones.update.badge"] }));
  return screen.findByTestId("update-panel");
};

describe("Phone with old settings", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("shows the next step after saving another extension", async () => {
    backend(ADMIN, "grandstream", {});
    const row = await screen.findByTestId(`phone-${MAC}`);
    expect(within(row).queryByText(en["phones.update.badge"])).toBeNull();
    await userEvent.click(within(row).getByRole("button", { name: en["common.edit"] }));
    const form = await screen.findByTestId("form-panel");
    await userEvent.selectOptions(within(form).getByLabelText(en["phones.field.extension"]), "1002");
    await userEvent.click(within(form).getByRole("button", { name: en["common.save"] }));

    const panel = await screen.findByTestId("update-panel");
    expect(await within(panel).findByText(en["phones.update.old"])).toBeInTheDocument();
    expect(panel.textContent).toContain("works with \u20661001\u2069");
    expect(within(panel).getByText(en["phones.update.step.grandstream"])).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: en["phones.update.send"] })).toBeNull();
    expect(await within(row).findByText(en["phones.update.badge"])).toBeInTheDocument();
  });

  it("sends the settings; only the phone's fetch is success", async () => {
    const { sent, set } = backend(ADMIN, "cisco-79xx", { send: "ready" }, "old");
    const panel = await openPanel();
    await userEvent.click(await within(panel).findByRole("button", { name: en["phones.update.send"] }));
    expect(await within(panel).findByText(en["phones.update.waiting"])).toBeInTheDocument();
    expect(sent).toEqual(["send"]);
    expect(within(panel).getByText(en["phones.update.old"])).toBeInTheDocument();

    set({ result: "not_fetched" });
    expect(await within(panel).findByText(en["phones.update.notFetched"], {}, { timeout: 5000 })).toBeInTheDocument();
    expect(within(panel).getByText(en["phones.update.step.cisco-79xx"])).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: en["phones.tftp.openButton"] })).toBeInTheDocument();

    set({ result: "fetched", settings_state: "current", old_extensions: [], registered: [] });
    expect(await within(panel).findByText(en["phones.update.current"], {}, { timeout: 5000 })).toBeInTheDocument();
    // Fetched is not registered.
    expect(within(panel).getByText(en["phones.update.notRegistered"])).toBeInTheDocument();
  }, 15000);

  it.each(["in_call", "not_registered", "other_address", "no_asterisk"] as const)("says why not instead of the button: %s", async (send) => {
    backend(ADMIN, "cisco-79xx", { send }, "old");
    const panel = await openPanel();
    expect(await within(panel).findByText(en[`phones.update.cannot.${send}`])).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: en["phones.update.send"] })).toBeNull();
  });

  it("is read-only for an operator", async () => {
    backend(OPERATOR, "cisco-79xx", { send: "ready" }, "old");
    const panel = await openPanel();
    expect(await within(panel).findByText(en["phones.update.old"])).toBeInTheDocument();
    await waitFor(() => expect(within(panel).getByText(en["phones.update.byHand"])).toBeInTheDocument());
    expect(within(panel).queryByRole("button", { name: en["phones.update.send"] })).toBeNull();
    expect(within(panel).queryByRole("button", { name: en["phones.tftp.openButton"] })).toBeNull();
  });
});

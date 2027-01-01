import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { formatMac, normalizeMac, validWebPassword, type WebPasswordState } from "../../api/phones";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";
import { validatePhone } from "./PhonesPage";

const NOW = "2026-12-25T00:00:00Z";

const NO_WEB: WebPasswordState = { source: null, set_at: null, fetched: false, earlier: false };

function backend(me: object, ciscoFile = "SEP001EBE123456.cnf.xml", web: WebPasswordState = NO_WEB) {
  const phones = [
    { mac: "001565abcdef", vendor: "yealink", model: "T54W", extension: "1001", accounts: ["1001"], max_accounts: 1, label: "Desk", firmware: "",
      has_link: true, fetched_at: null, fetched_ip: null, web_password: web, created_at: NOW, updated_at: NOW },
    { mac: "001ebe123456", vendor: "cisco-79xx", model: "7962", extension: "1003", accounts: ["1003"], max_accounts: 1, label: "", firmware: "",
      has_link: true, fetched_at: null, fetched_ip: null, web_password: null, created_at: NOW, updated_at: NOW },
  ];
  const tftpClosed = { server: "192.0.2.10", file_name: ciscoFile, open: false, expires_in: null,
    registration_check: null, fetched_at: null, fetched_ip: null, password_length: 24, password_lengths: { "1003": 24 }, missing: null };
  let tftp: object = tftpClosed;
  const sent: { key: string; body?: unknown }[] = [];
  const ext = (n: string, name: string) => ({ number: n, display_name: name, enabled: true, call_permission: "national",
    outbound_caller_id: null, voicemail: false, created_at: NOW, updated_at: NOW });
  fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /phones": () => ({ status: 200, body: phones }),
    "POST /phones": (init) => {
      const body = JSON.parse(String(init?.body));
      sent.push({ key: "POST", body });
      phones.push({ ...body, mac: normalizeMac(body.mac), has_link: true, fetched_at: null, fetched_ip: null,
        web_password: null, created_at: NOW, updated_at: NOW });
      return { status: 201, body: phones.at(-1) };
    },
    "GET /phones/001565abcdef/provisioning": {
      status: 200,
      body: { url: "http://192.0.2.10:8485/p/TOKEN/", file_name: "001565abcdef.cfg",
        file_url: "http://192.0.2.10:8485/p/TOKEN/001565abcdef.cfg", fetched_at: null, fetched_ip: null },
    },
    "POST /phones/001565abcdef/provisioning": () => {
      sent.push({ key: "renew" });
      return { status: 200, body: { url: "http://192.0.2.10:8485/p/NEW/", file_name: "001565abcdef.cfg",
        file_url: "http://192.0.2.10:8485/p/NEW/001565abcdef.cfg", fetched_at: null, fetched_ip: null } };
    },
    "POST /phones/softphone/1002": () => {
      sent.push({ key: "softphone" });
      return { status: 200, body: { url: "http://192.0.2.10:8485/s/TOKEN/linphone.xml", qr: "data:image/svg+xml,QR",
        expires_in: 900, server: "192.0.2.10", port: 5060, username: "1002" } };
    },
    "GET /phones/001ebe123456/tftp": () => ({ status: 200, body: tftp }),
    "POST /phones/001ebe123456/tftp": () => {
      sent.push({ key: "tftp-open" });
      tftp = { ...tftpClosed, open: true, expires_in: 900, registration_check: true };
      return { status: 200, body: tftp };
    },
    "DELETE /phones/001ebe123456/tftp": () => {
      sent.push({ key: "tftp-close" });
      tftp = tftpClosed;
      return { status: 204 };
    },
    "POST /extensions/1003/regenerate-secret": () => {
      sent.push({ key: "short-password" });
      tftp = { ...tftp, password_length: 12, password_lengths: { "1003": 12 } };
      return { status: 200, body: { number: "1003", password: "abcdefgh1234" } };
    },
    "PUT /phones/001565abcdef": (init) => {
      sent.push({ key: "PUT", body: JSON.parse(String(init?.body)) });
      return { status: 200, body: phones[0] };
    },
    "GET /phones/001565abcdef/web-password": () => {
      sent.push({ key: "reveal" });
      return { status: 200, body: { username: "admin", password: "Own-pass-1", source: "phone" } };
    },
    "POST /settings/phones/web-password/generate": {
      status: 200,
      body: { username: "admin", password: "Made-pass-22", source: "generated" },
    },
    "GET /settings/phones": { status: 200, body: { enabled: false, set_at: null } },
    "PUT /settings/phones": (init) => {
      const body = JSON.parse(String(init?.body));
      sent.push({ key: "default", body });
      return { status: 200, body: { enabled: body.password !== null, set_at: body.password === null ? null : NOW } };
    },
    "GET /phones/001565abcdef/config": {
      status: 200,
      body: { file_name: "001565abcdef.cfg", content: "#!version:1.0.0.1\naccount.1.user_name = 1001\n",
        web_password_hidden: true },
    },
    "GET /extensions": {
      status: 200,
      body: {
        items: [ext("1001", "Reception"), ext("1002", "Sales"), ext("1003", "Store")],
        total: 3,
        page: 1,
        page_size: 200,
      },
    },
  });
  return { sent };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Phones page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("lists phones and adds one for a free extension", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/phones");
    const row = await screen.findByTestId("phone-001565abcdef");
    expect(within(row).getByText("00:15:65:AB:CD:EF")).toBeInTheDocument();
    expect(within(row).getByText("Reception")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: en["phones.create"] }));
    const dialog = await screen.findByRole("dialog");
    const extSelect = within(dialog).getByLabelText(en["phones.field.extension"]);
    // 1001 already has a phone: only 1002 is offered.
    expect(within(extSelect).queryByText("1001 · Reception")).toBeNull();
    await userEvent.type(within(dialog).getByLabelText(en["phones.field.mac"]), "nope");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(await within(dialog).findByText(en["phones.form.macInvalid"])).toBeInTheDocument();
    const mac = within(dialog).getByLabelText(en["phones.field.mac"]);
    await userEvent.clear(mac);
    await userEvent.type(mac, "c0-74-ad-00-00-02");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["phones.field.vendor"]), "grandstream");
    await userEvent.selectOptions(extSelect, "1002");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.body).toMatchObject({ mac: "c0-74-ad-00-00-02", vendor: "grandstream", accounts: ["1002"] });
    expect(await screen.findByTestId("phone-c074ad000002")).toBeInTheDocument();
  });

  it("gives a phone two extensions, and not more than its model can have", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/phones");
    await screen.findByTestId("phone-001565abcdef");
    await userEvent.click(screen.getByRole("button", { name: en["phones.create"] }));
    const dialog = await screen.findByRole("dialog");
    const line = (n: number) => en["phones.field.account"].replace("{{n}}", String(n));
    await userEvent.type(within(dialog).getByLabelText(en["phones.field.mac"]), "c074ad000002");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["phones.field.vendor"]), "grandstream");
    expect(within(dialog).queryByLabelText(line(2))).toBeNull();
    const model = within(dialog).getByLabelText(en["phones.field.model"]);
    await userEvent.type(model, "GXP1625");
    await userEvent.selectOptions(within(dialog).getByLabelText(line(2)), "1002");
    // Once on a phone only.
    expect(within(within(dialog).getByLabelText(line(1))).queryByText("1002 · Sales")).toBeNull();
    // Another model: nothing is dropped, it has to be removed here first.
    await userEvent.clear(model);
    await userEvent.type(model, "GXP1610");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["phones.form.tooMany"].replace("{{max}}", "1"))).toBeInTheDocument();
    expect(sent).toHaveLength(0);
    await userEvent.clear(model);
    await userEvent.type(model, "GXP1625");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.body).toMatchObject({ model: "GXP1625", accounts: [null, "1002"] });
  });

  it("shows the provisioning link, renews it and shows the settings file", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/phones");
    const row = await screen.findByTestId("phone-001565abcdef");
    await userEvent.click(within(row).getByRole("button", { name: en["phones.config"] }));
    expect((await screen.findByTestId("phone-link")).textContent).toBe("http://192.0.2.10:8485/p/TOKEN/");
    await userEvent.click(screen.getByRole("button", { name: en["phones.renew"] }));
    expect(screen.getByText(en["phones.renewConfirm"])).toBeInTheDocument();
    const confirmBox = screen.getByText(en["phones.renewConfirm"]).parentElement as HTMLElement;
    await userEvent.click(within(confirmBox).getByRole("button", { name: en["phones.renew"] }));
    await waitFor(() => expect(screen.getByTestId("phone-link").textContent).toBe("http://192.0.2.10:8485/p/NEW/"));
    expect(sent).toContainEqual({ key: "renew" });
    await userEvent.click(screen.getByRole("button", { name: en["phones.showFile"] }));
    const pre = await screen.findByTestId("phone-config");
    expect(pre.textContent).toContain("account.1.user_name = 1001");
    expect(screen.getByText("001565abcdef.cfg")).toBeInTheDocument();
    expect(screen.getByText(en["phones.web.hidden"])).toBeInTheDocument();
  });

  it("opens a Cisco 79xx phone's file over TFTP", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/phones");
    const row = await screen.findByTestId("phone-001ebe123456");
    await userEvent.click(within(row).getByRole("button", { name: en["phones.config"] }));
    expect((await screen.findByTestId("tftp-server")).textContent).toBe("192.0.2.10");
    // The MAC keeps its order in a right-to-left title: isolated as left-to-right text.
    expect(screen.getByRole("dialog").textContent).toContain("\u206600:1E:BE:12:34:56\u2069");
    expect(screen.getByText(/\*\*#/)).toBeInTheDocument();
    expect(screen.queryByTestId("phone-link")).toBeNull();
    expect(screen.getByTestId("tftp-state").textContent).toBe(en["phones.tftp.closed"]);
    await userEvent.click(screen.getByRole("button", { name: en["phones.tftp.openButton"] }));
    await waitFor(() => expect(screen.getByTestId("tftp-state").textContent).toContain(en["phones.tftp.closesOnRegister"]));
    expect(sent).toContainEqual({ key: "tftp-open" });
    await userEvent.click(screen.getByRole("button", { name: en["phones.tftp.closeButton"] }));
    await waitFor(() => expect(screen.getByTestId("tftp-state").textContent).toBe(en["phones.tftp.closed"]));
    expect(sent).toContainEqual({ key: "tftp-close" });

    const short = en["phones.tftp.shortButton"].replace("{{max}}", "12");
    await userEvent.click(screen.getByRole("button", { name: short }));
    const confirmBox = screen.getByText(en["phones.tftp.shortConfirm"].replace("{{extension}}", "1003"))
      .parentElement as HTMLElement;
    await userEvent.click(within(confirmBox).getByRole("button", { name: short }));
    await waitFor(() => expect(sent).toContainEqual({ key: "short-password" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: short })).toBeNull());
  });

  it("tells how to unlock a 7940 or 7960", async () => {
    backend(ADMIN, "SIP001EBE123456.cnf");
    renderAt("/phones");
    const row = await screen.findByTestId("phone-001ebe123456");
    await userEvent.click(within(row).getByRole("button", { name: en["phones.config"] }));
    expect(await screen.findByText(/Unlock Config with the password cisco/)).toBeInTheDocument();
    expect(screen.queryByText(/\*\*#/)).toBeNull();
  });

  it("makes a one-time softphone link with a QR code", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/phones");
    await screen.findByTestId("phone-001565abcdef");
    await userEvent.click(screen.getByRole("button", { name: en["phones.softphone"] }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByRole("option", { name: "1002 · Sales" })).toBeInTheDocument());
    await userEvent.selectOptions(within(dialog).getByLabelText(en["phones.field.extension"]), "1002");
    await userEvent.click(within(dialog).getByRole("button", { name: en["phones.softphoneMake"] }));
    const box = await within(dialog).findByTestId("softphone-link");
    expect(within(box).getByRole("img", { name: en["phones.softphoneQr"] }).getAttribute("src")).toBe("data:image/svg+xml,QR");
    expect(within(box).getByText("http://192.0.2.10:8485/s/TOKEN/linphone.xml")).toBeInTheDocument();
    expect(sent).toContainEqual({ key: "softphone" });
  });

  async function edit(mac: string) {
    renderAt("/phones");
    const row = await screen.findByTestId(`phone-${mac}`);
    await userEvent.click(within(row).getByRole("button", { name: en["common.edit"] }));
    return within(await screen.findByRole("dialog"));
  }

  it("sets a phone's web page password and says when it reaches the phone", async () => {
    const { sent } = backend(ADMIN);
    const dialog = await edit("001565abcdef");
    expect(dialog.getByText(en["phones.web.untouched"])).toBeInTheDocument();
    const input = dialog.getByLabelText(en["phones.web.field"]);
    await userEvent.type(input, "short");
    await userEvent.click(dialog.getByRole("button", { name: en["common.save"] }));
    expect(await dialog.findByText(en["phones.web.rule.yealink"])).toBeInTheDocument();
    expect(sent).toHaveLength(0);
    await userEvent.click(dialog.getByRole("button", { name: en["phones.web.generate"] }));
    await waitFor(() => expect(input).toHaveValue("Made-pass-22"));
    expect(dialog.getByText(en["phones.web.nextProvision"])).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.body).toMatchObject({ web_password: "Made-pass-22" });
  });

  it("asks only to switch a Grandstream phone off and on", async () => {
    backend(ADMIN);
    const dialog = await edit("001565abcdef");
    await userEvent.selectOptions(dialog.getByLabelText(en["phones.field.vendor"]), "grandstream");
    await userEvent.type(dialog.getByLabelText(en["phones.web.field"]), "abc123");
    expect(dialog.getByText(en["phones.web.nextProvisionRestart"])).toBeInTheDocument();
    expect(dialog.queryByText(en["phones.web.nextProvision"])).not.toBeInTheDocument();
  });

  it("shows, keeps and removes a web page password", async () => {
    const { sent } = backend(ADMIN, undefined, { source: "phone", set_at: NOW, fetched: false, earlier: true });
    const dialog = await edit("001565abcdef");
    expect(dialog.getByTestId("web-password-fetched").textContent).toContain("has not fetched");
    expect(sent).toHaveLength(0); // shown, and written to the audit log, only on request
    await userEvent.click(dialog.getByRole("button", { name: en["phones.web.show"] }));
    await waitFor(() => expect(sent).toContainEqual({ key: "reveal" }));
    await userEvent.click(dialog.getByRole("button", { name: en["phones.web.remove"] }));
    expect(dialog.getByText(en["phones.web.removeNote"])).toBeInTheDocument();
    await userEvent.click(dialog.getByRole("button", { name: en["phones.web.keep"] }));
    await userEvent.click(dialog.getByRole("button", { name: en["phones.web.remove"] }));
    await userEvent.click(dialog.getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent.at(-1)).toMatchObject({ key: "PUT", body: { web_password: "" } }));
  });

  it("does not claim that the phone took the password, and keeps other edits apart from it", async () => {
    const { sent } = backend(ADMIN, undefined, { source: "default", set_at: NOW, fetched: true, earlier: true });
    const dialog = await edit("001565abcdef");
    expect(dialog.getByTestId("web-password-fetched").textContent).toContain("cannot see whether");
    await userEvent.click(dialog.getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.body).not.toHaveProperty("web_password");
  });

  it("offers no web page password for other brands", async () => {
    backend(ADMIN);
    const dialog = await edit("001ebe123456");
    expect(dialog.queryByText(en["phones.web.title"])).toBeNull();
  });

  it("sets the default web page password on the System page", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/system/calls");
    const form = within(await screen.findByTestId("phone-web-default"));
    expect(form.getByText(en["phones.web.defaultOff"])).toBeInTheDocument();
    await userEvent.click(form.getByRole("button", { name: en["common.save"] }));
    expect(sent).toHaveLength(0);
    await userEvent.type(form.getByLabelText(en["phones.web.field"]), "Default-pass-3");
    await userEvent.click(form.getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent).toContainEqual({ key: "default", body: { password: "Default-pass-3" } }));
    await userEvent.click(await form.findByRole("button", { name: en["phones.web.off"] }));
    expect(form.getByText(en["phones.web.offConfirm"])).toBeInTheDocument();
    await userEvent.click(form.getByRole("button", { name: en["phones.web.off"] }));
    await waitFor(() => expect(sent).toContainEqual({ key: "default", body: { password: null } }));
    expect(await form.findByText(en["phones.web.defaultOff"])).toBeInTheDocument();
  });

  it("checks web page passwords like the API", () => {
    expect(validWebPassword("abc123", ["grandstream"])).toBe(true);
    expect(validWebPassword("a".repeat(26), ["grandstream"])).toBe(false);
    expect(validWebPassword("Abcdef12", ["yealink", "cisco-mpp"])).toBe(true);
    expect(validWebPassword("abcdef12", ["yealink"])).toBe(false);
    expect(validWebPassword("Abbbb11c", ["yealink"])).toBe(false);
    expect(validWebPassword("Abc:def12", ["yealink"])).toBe(false);
    expect(validWebPassword("Abc def12", ["cisco-mpp"])).toBe(false);
    expect(validWebPassword("Abcdef12", ["generic"])).toBe(false);
  });

  it("is read-only for operators", async () => {
    backend(OPERATOR);
    renderAt("/phones");
    await screen.findByTestId("phone-001565abcdef");
    expect(screen.queryByRole("button", { name: en["phones.create"] })).toBeNull();
    expect(screen.queryByRole("button", { name: en["common.edit"] })).toBeNull();
    expect(screen.getByRole("link", { name: en["phones.export"] })).toBeInTheDocument();
  });

  it("checks MAC, model and note like the API", () => {
    expect(normalizeMac("0015.65AB.CDEF")).toBe("001565abcdef");
    expect(normalizeMac("01:00:5e:00:00:01")).toBeNull();
    expect(normalizeMac("ff:ff:ff:ff:ff:ff")).toBeNull();
    expect(formatMac("001565abcdef")).toBe("00:15:65:AB:CD:EF");
    expect(validatePhone({ mac: "00:15:65:AB:CD:EF", model: "CP-8841-3PCC", label: "" })).toEqual({});
    expect(validatePhone({ model: "<x>", label: 'a"b', firmware: "a/b" })).toEqual({
      model: "phones.form.modelInvalid",
      label: "phones.form.labelInvalid",
      firmware: "phones.form.firmwareInvalid",
    });
  });
});

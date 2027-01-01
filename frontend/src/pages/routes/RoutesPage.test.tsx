import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { validateRoute } from "../../api/trunks";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const NOW = "2026-12-22T00:00:00Z";
const T = (name: string, label: string) => ({ name, label, type: "registration", host: "h", port: 5060, codecs: ["alaw"], enabled: true, has_password: true });
const E = (number: string, display_name: string) => ({ number, display_name, enabled: true, call_permission: "national", outbound_caller_id: null, created_at: NOW, updated_at: NOW });

function backend(me: object) {
  const outbound = new Map<string, Record<string, unknown>>();
  const inbound = new Map<string, Record<string, unknown>>();
  let settings: Record<string, unknown> = {
    max_outbound_calls: null,
    inbound_default: { type: "extension", target: "1001" },
    timezone: "Asia/Tehran",
    call_waiting: true,
    call_messages: false,
  };
  const sent: Record<string, unknown>[] = [];
  fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /trunks": { status: 200, body: [T("main", "Main provider"), T("backup", "Backup provider")] },
    "GET /extensions": { status: 200, body: { items: [E("1001", "Reception"), E("1002", "Sales")], total: 2, page: 1, page_size: 200 } },
    "GET /menus": { status: 200, body: [{ number: "2000", name: "Main menu", options: [], fallback: { type: "hangup" } }] },
    "GET /schedules": { status: 200, body: [{ id: 3, name: "Office", ranges: [], holidays: [], open_now: false, timezone: "Asia/Tehran" }] },
    "GET /outbound-routes": () => ({ status: 200, body: [...outbound.values()] }),
    "POST /outbound-routes": (init) => {
      const body = JSON.parse(String(init?.body));
      sent.push(body);
      outbound.set(body.name, body);
      return { status: 201, body };
    },
    "GET /inbound-routes": () => ({ status: 200, body: [...inbound.values()] }),
    "POST /inbound-routes": (init) => {
      const body = JSON.parse(String(init?.body));
      sent.push(body);
      inbound.set(body.did, body);
      return { status: 201, body };
    },
    "DELETE /inbound-routes/02155550000": () => {
      inbound.delete("02155550000");
      return { status: 204 };
    },
    "GET /settings/calls": () => ({ status: 200, body: settings }),
    "PUT /settings/calls": (init) => {
      const body = JSON.parse(String(init?.body));
      sent.push(body);
      settings = { ...settings, ...body };
      return { status: 200, body: settings };
    },
  });
  const change = (values: Record<string, unknown>) => {
    settings = { ...settings, ...values };
  };
  return { outbound, inbound, sent, settings: () => settings, change };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Routes page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("operator sees routes and settings read-only", async () => {
    backend(OPERATOR);
    renderAt("/routes");
    expect(await screen.findByText(en["routes.empty"])).toBeInTheDocument();
    expect(await screen.findByLabelText(en["routes.settings.max"])).toBeDisabled();
    expect(screen.queryByRole("button", { name: en["routes.create"] })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en["common.save"] })).not.toBeInTheDocument();
  });

  it("creates an outbound route with two trunks in order", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/routes");
    await screen.findByText(en["routes.empty"]);
    await waitFor(() => expect(screen.getByRole("button", { name: en["routes.create"] })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: en["routes.create"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.name"]), "outside");
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.label"]), "Outside calls");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: en["routes.form.addTrunk"] }), "backup");
    await userEvent.click(within(dialog).getByRole("button", { name: "Move Backup provider up" }));
    const prepend = within(dialog).getByRole("textbox", { name: `${en["routes.field.prepend"]} 1` });
    await userEvent.type(prepend, "x");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["routes.form.patternInvalid"])).toBeInTheDocument();
    await userEvent.clear(prepend);
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent[0]).toEqual({
      name: "outside",
      label: "Outside calls",
      position: 100,
      patterns: [{ prefix: "9", match: "X.", prepend: "" }],
      trunks: ["backup", "main"],
      enabled: true,
    });
    expect(await screen.findByTestId("route-outside")).toHaveTextContent("Backup provider → Main provider");
  });

  it("adds and deletes an inbound route", async () => {
    const { inbound } = backend(ADMIN);
    renderAt("/routes");
    await screen.findByText(en["inbound.empty"]);
    await waitFor(() => expect(screen.getByRole("button", { name: en["inbound.create"] })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: en["inbound.create"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(en["inbound.field.did"]), "021 5555-0000");
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.label"]), "Main number");
    const which = `${en["inbound.field.destination"]}: which extension`;
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: which }), "1002");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(inbound.get("02155550000")).toEqual({
      did: "02155550000",
      label: "Main number",
      destination: { type: "extension", target: "1002" },
      schedule_id: null,
      closed_destination: null,
      enabled: true,
    });
    const row = await screen.findByTestId("inbound-02155550000");
    expect(row).toHaveTextContent("Extension 1002 · Sales");
    await userEvent.click(within(row).getByRole("button", { name: en["common.delete"] }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: en["common.delete"] }));
    await waitFor(() => expect(screen.queryByTestId("inbound-02155550000")).not.toBeInTheDocument());
  });

  it("warns about messages the chosen voice does not have", async () => {
    const { change } = backend(ADMIN);
    change({ call_messages_missing: ["rpbx-offline"] });
    renderAt("/routes");
    const option = await screen.findByRole("switch", { name: en["routes.settings.messages"] });
    expect(screen.queryByText(en["routes.settings.messagesMissing"])).not.toBeInTheDocument();
    await userEvent.click(option);
    const warning = screen.getByText(en["routes.settings.messagesMissing"]).parentElement as HTMLElement;
    expect(warning).toHaveTextContent(`${en["callMessages.rpbx-offline"]} (rpbx-offline)`);
    expect(warning).not.toHaveTextContent("rpbx-busy");
    expect(within(warning).getByRole("link")).toHaveAttribute("href", "/system/prompts");
  });

  it("switches the survey on only with a voice that can play it", async () => {
    const { change, settings } = backend(ADMIN);
    change({ survey: false, survey_missing: [] });
    renderAt("/routes");
    const option = await screen.findByRole("switch", { name: en["routes.settings.survey"] });
    await userEvent.click(option);
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    expect(await screen.findByText(en["routes.settings.saved"])).toBeInTheDocument();
    expect(settings()).toMatchObject({ survey: true });
  });

  it("names the sentences of the survey that are missing", async () => {
    const { change } = backend(ADMIN);
    change({ survey: false, survey_missing: ["rpbx-survey-ask"] });
    renderAt("/routes");
    expect(await screen.findByRole("switch", { name: en["routes.settings.survey"] })).toBeDisabled();
    const warning = screen.getByText(en["routes.settings.surveyMissing"]).parentElement as HTMLElement;
    expect(warning).toHaveTextContent(`${en["callMessages.rpbx-survey-ask"]} (rpbx-survey-ask)`);
  });

  it("says that changes are not saved and asks before the page is left", async () => {
    const { settings } = backend(ADMIN);
    renderAt("/routes");
    const option = await screen.findByRole("switch", { name: en["routes.settings.messages"] });
    expect(screen.queryByText(en["unsaved.note"])).not.toBeInTheDocument();
    await userEvent.click(option);
    expect(screen.getByText(en["unsaved.note"])).toBeInTheDocument();
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(true);

    const leave = () => userEvent.click(screen.getAllByRole("link", { name: en["nav.extensionsPhones"] })[0]);
    await leave();
    const dialog = await screen.findByRole("dialog", { name: en["unsaved.title"] });
    await userEvent.click(within(dialog).getByRole("button", { name: en["unsaved.stay"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(window.location.pathname).toBe("/routes");
    expect(option).toBeChecked();

    await leave();
    await userEvent.click(await screen.findByRole("button", { name: en["unsaved.leave"] }));
    await waitFor(() => expect(window.location.pathname).toBe("/extensions"));
    expect(settings().call_messages).toBe(false);
  });

  it("does not ask when the changes are saved or taken back", async () => {
    backend(ADMIN);
    renderAt("/routes");
    const option = await screen.findByRole("switch", { name: en["routes.settings.messages"] });
    await userEvent.click(option);
    await userEvent.click(option);
    expect(screen.queryByText(en["unsaved.note"])).not.toBeInTheDocument();
    await userEvent.click(option);
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    expect(await screen.findByText(en["routes.settings.saved"])).toBeInTheDocument();
    expect(screen.queryByText(en["unsaved.note"])).not.toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("link", { name: en["nav.extensionsPhones"] })[0]);
    await waitFor(() => expect(window.location.pathname).toBe("/extensions"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("saves the call settings", async () => {
    const { settings } = backend(ADMIN);
    renderAt("/routes");
    const max = await screen.findByLabelText(en["routes.settings.max"]);
    await userEvent.type(max, "0");
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    expect(screen.getByText(en["routes.settings.maxInvalid"])).toBeInTheDocument();
    await userEvent.clear(max);
    await userEvent.type(max, "4");
    await userEvent.selectOptions(screen.getByLabelText(en["routes.settings.default"]), "hangup");
    await userEvent.click(screen.getByRole("switch", { name: en["routes.settings.callWaiting"] }));
    await userEvent.click(screen.getByRole("switch", { name: en["routes.settings.messages"] }));
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    expect(await screen.findByText(en["routes.settings.saved"])).toBeInTheDocument();
    expect(settings()).toMatchObject({ max_outbound_calls: 4, inbound_default: { type: "hangup" }, call_waiting: false, call_messages: true });
  });

  it("routes a number to a voice menu with office hours", async () => {
    const { inbound } = backend(ADMIN);
    renderAt("/routes");
    await screen.findByText(en["inbound.empty"]);
    await waitFor(() => expect(screen.getByRole("button", { name: en["inbound.create"] })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: en["inbound.create"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(en["inbound.field.did"]), "02155550000");
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.label"]), "IVR");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["inbound.field.destination"]), "menu");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["inbound.field.schedule"]), "3");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["inbound.field.closed"]), "extension");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(inbound.get("02155550000")).toMatchObject({
      destination: { type: "menu", target: "2000" },
      schedule_id: 3,
      closed_destination: { type: "extension", target: "1001" },
    });
    const row = await screen.findByTestId("inbound-02155550000");
    expect(row).toHaveTextContent("Voice menu 2000 · Main menu");
    expect(row).toHaveTextContent("Office; closed: Extension 1001 · Reception");
  });
});

describe("validateRoute", () => {
  it("checks patterns and trunks", () => {
    const ok = { label: "Out", position: "100", patterns: [{ prefix: "9", match: "0[1-8]X.", prepend: "" }], trunks: ["a"] };
    expect(validateRoute(ok)).toEqual({});
    expect(validateRoute({ ...ok, patterns: [{ prefix: "9", match: "X.;", prepend: "" }], trunks: [] })).toEqual({
      "pattern-0": "routes.form.patternInvalid",
      trunks: "routes.form.trunksNeeded",
    });
  });
});

import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import fa from "../../../locales/fa.json";
import { validateTrunk } from "../../api/trunks";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

type T = Record<string, unknown> & { name: string };

function trunk(name: string, label: string, extra: object = {}): T {
  const now = "2026-12-22T00:00:00Z";
  return {
    name,
    label,
    type: "registration",
    host: "sip.example.net",
    port: 5060,
    transport: "udp",
    username: "2100",
    auth_username: null,
    from_user: null,
    from_domain: null,
    codecs: ["alaw", "ulaw"],
    caller_id: null,
    max_channels: null,
    enabled: true,
    has_password: true,
    created_at: now,
    updated_at: now,
    ...extra,
  };
}

function backend(me: object, initial: T[] = [trunk("main", "Main provider")]) {
  const db = new Map(initial.map((t) => [t.name, t]));
  const bodies: Record<string, unknown>[] = [];
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /trunks": () => ({ status: 200, body: [...db.values()] }),
    "GET /status/trunks": () => ({
      status: 200,
      body: {
        asterisk_state: "up",
        error: null,
        checked_at: "2026-12-22T00:00:00Z",
        items: [...db.values()].map((t) => ({
          name: t.name,
          label: t.label,
          type: t.type,
          enabled: t.enabled,
          state: t.name === "main" ? "registered" : "rejected",
          registration: null,
          rtt_ms: null,
        })),
      },
    }),
    "POST /trunks": (init) => {
      const body = JSON.parse(String(init?.body));
      bodies.push(body);
      if (db.has(body.name)) return { status: 409, body: { error: { code: "trunk.exists" } } };
      db.set(body.name, trunk(body.name, body.label, { ...body, password: undefined, has_password: !!body.password }));
      return { status: 201, body: db.get(body.name) };
    },
    "PATCH /trunks/main": (init) => {
      const body = JSON.parse(String(init?.body));
      bodies.push(body);
      db.set("main", { ...db.get("main")!, ...body });
      return { status: 200, body: db.get("main") };
    },
    "DELETE /trunks/main": () => {
      db.delete("main");
      return { status: 204 };
    },
    "GET /trunks/main/secret": { status: 200, body: { name: "main", password: "Provider-Pass-1" } },
  });
  return { db, calls, bodies };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Trunks page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("lists trunks with their status; operator gets no actions", async () => {
    backend(OPERATOR);
    renderAt("/trunks");
    const row = await screen.findByTestId("trunk-main");
    await waitFor(() => expect(row).toHaveTextContent(en["trunks.state.registered"]));
    expect(row).toHaveTextContent("sip.example.net:5060");
    expect(screen.queryByRole("button", { name: en["trunks.create"] })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en["common.edit"] })).not.toBeInTheDocument();
  });

  it("creates a trunk from the test provider template", async () => {
    const { db, bodies } = backend(ADMIN);
    renderAt("/trunks");
    await screen.findByTestId("trunk-main");
    await userEvent.click(screen.getByRole("button", { name: en["trunks.create"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["trunks.templates.label"]), "test");
    expect(within(dialog).getByLabelText(en["trunks.field.host"])).toHaveValue("127.0.0.1");
    expect(within(dialog).getByLabelText(en["trunks.field.port"])).toHaveValue("5090");
    // Nothing is sent while required fields are missing.
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(bodies).toHaveLength(0);
    expect(within(dialog).getAllByText(en["trunks.form.credentialsNeeded"]).length).toBe(1);
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.name"]), "sim");
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.label"]), "Test provider");
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.password"]), "SimTrunk-Pass-123");
    await userEvent.type(within(dialog).getByLabelText(en["trunks.field.max_channels"]), "2");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(bodies[0]).toMatchObject({
      name: "sim",
      type: "registration",
      host: "127.0.0.1",
      port: 5090,
      username: "9000",
      password: "SimTrunk-Pass-123",
      max_channels: 2,
      caller_id: null,
    });
    expect(db.has("sim")).toBe(true);
    expect(await screen.findByTestId("trunk-sim")).toHaveTextContent(en["trunks.state.rejected"]);
  });

  it("edits without resending the password, reveals it, and deletes", async () => {
    const { db, bodies, calls } = backend(ADMIN);
    renderAt("/trunks");
    const row = await screen.findByTestId("trunk-main");
    await userEvent.click(within(row).getByRole("button", { name: en["common.edit"] }));
    let dialog = await screen.findByRole("dialog");
    const label = within(dialog).getByLabelText(en["trunks.field.label"]);
    await userEvent.clear(label);
    await userEvent.type(label, "Provider A");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(bodies[0]).not.toHaveProperty("password");
    expect(db.get("main")?.label).toBe("Provider A");

    await userEvent.click(within(row).getByRole("button", { name: en["extensions.password"] }));
    dialog = await screen.findByRole("dialog");
    expect(calls).not.toContain("GET /trunks/main/secret");
    await userEvent.click(within(dialog).getByRole("button", { name: en["trunks.reveal"] }));
    expect(await within(dialog).findByTestId("secret")).toHaveTextContent("Provider-Pass-1");
    await userEvent.click(within(dialog).getAllByRole("button", { name: en["common.close"] })[0]);

    await userEvent.click(within(row).getByRole("button", { name: en["common.delete"] }));
    dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.delete"] }));
    await waitFor(() => expect(screen.queryByTestId("trunk-main")).not.toBeInTheDocument());
    expect(screen.getByText(en["trunks.empty"])).toBeInTheDocument();
  });

  it("shows the API error in Persian", async () => {
    backend(ADMIN);
    await act(() => i18n.changeLanguage("fa"));
    renderAt("/trunks");
    await screen.findByTestId("trunk-main");
    await userEvent.click(screen.getByRole("button", { name: fa["trunks.create"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(fa["trunks.field.name"]), "main");
    await userEvent.type(within(dialog).getByLabelText(fa["trunks.field.label"]), "Again");
    await userEvent.type(within(dialog).getByLabelText(fa["trunks.field.host"]), "sip.example.net");
    await userEvent.type(within(dialog).getByLabelText(fa["trunks.field.username"]), "2100");
    await userEvent.type(within(dialog).getByLabelText(fa["trunks.field.password"]), "pw-1234");
    await userEvent.click(within(dialog).getByRole("button", { name: fa["common.save"] }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(fa["errors.trunk.exists"]);
  });
});

describe("validateTrunk", () => {
  const ok = {
    name: "main",
    label: "Main",
    type: "ip" as const,
    host: "10.0.0.1",
    port: "5060",
    username: "",
    auth_username: "",
    from_user: "",
    from_domain: "",
    password: "",
    hasPassword: false,
    codecs: ["alaw"],
    caller_id: "",
    max_channels: "",
  };
  it("accepts a plain IP trunk and flags bad values", () => {
    expect(validateTrunk(ok)).toEqual({});
    expect(Object.keys(validateTrunk({ ...ok, name: "Main", host: "bad host", port: "70000" })).sort()).toEqual([
      "host",
      "name",
      "port",
    ]);
    expect(validateTrunk({ ...ok, max_channels: "501", caller_id: "1" })).toMatchObject({
      max_channels: "trunks.form.maxChannelsInvalid",
      caller_id: "common.callerIdInvalid",
    });
    expect(validateTrunk({ ...ok, password: 'a;b"' }).password).toBe("trunks.form.passwordInvalid");
    expect(validateTrunk({ ...ok, type: "registration", username: "u", hasPassword: true })).toEqual({});
  });
});

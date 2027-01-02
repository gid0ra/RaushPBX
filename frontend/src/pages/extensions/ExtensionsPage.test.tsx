import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import fa from "../../../locales/fa.json";
import { validateExtension } from "../../api/extensions";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

type Ext = {
  number: string;
  display_name: string;
  enabled: boolean;
  call_permission: string;
  outbound_caller_id: string | null;
  call_waiting: string;
  created_at: string;
  updated_at: string;
};

function ext(number: string, name: string, enabled = true): Ext {
  const now = "2026-12-22T00:00:00Z";
  return {
    number,
    display_name: name,
    enabled,
    call_permission: "national",
    outbound_caller_id: null,
    call_waiting: "default",
    created_at: now,
    updated_at: now,
  };
}

/** In-memory backend for the extension endpoints. */
function backend(me: object, initial: Ext[] = [ext("1001", "Reception"), ext("1002", "Sales")]) {
  const db = new Map(initial.map((e) => [e.number, e]));
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /extensions": (_init, url) => {
      const q = (url.searchParams.get("search") ?? "").toLowerCase();
      const page = Number(url.searchParams.get("page") ?? 1);
      const size = Number(url.searchParams.get("page_size") ?? 200);
      const all = [...db.values()]
        .filter((e) => !q || e.number.includes(q) || e.display_name.toLowerCase().includes(q))
        .sort((a, b) => a.number.localeCompare(b.number));
      return {
        status: 200,
        body: { items: all.slice((page - 1) * size, page * size), total: all.length, page, page_size: size },
      };
    },
    "GET /status/extensions": () => ({
      status: 200,
      body: {
        asterisk_state: "up",
        error: null,
        checked_at: "2026-12-22T00:00:00Z",
        items: [...db.values()].map((e) => ({
          number: e.number,
          display_name: e.display_name,
          enabled: e.enabled,
          state: e.number === "1001" ? "online" : "offline",
          contacts:
            e.number === "1001"
              ? [{ ip: "192.168.1.50", port: 5060, user_agent: "Yealink", status: "Reachable", rtt_ms: 3, expires_at: null }]
              : [],
        })),
      },
    }),
    "GET /extensions/1030": () => ({ status: 200, body: db.get("1030") }),
    "GET /phones": {
      status: 200,
      body: [{ mac: "001122334455", vendor: "yealink", model: "T46U", extension: "1001", label: "", fetched_at: null }],
    },
    "GET /queues": {
      status: 200,
      body: [
        { number: "2200", name: "Sales", members: ["1001"] },
        { number: "2201", name: "Support", members: ["1002"] },
      ],
    },
    "GET /ring-groups": { status: 200, body: [] },
    "POST /extensions": (init) => {
      const body = JSON.parse(String(init?.body));
      if (db.has(body.number)) return { status: 409, body: { error: { code: "extension.exists" } } };
      db.set(body.number, ext(body.number, body.display_name, body.enabled));
      return { status: 201, body: { ...db.get(body.number), password: body.password ?? "GeneratedPass1234567" } };
    },
    "PATCH /extensions/1002": (init) => {
      const body = JSON.parse(String(init?.body));
      db.set("1002", { ...db.get("1002")!, ...body });
      return { status: 200, body: db.get("1002") };
    },
    "DELETE /extensions/1002": () => {
      db.delete("1002");
      return { status: 204 };
    },
    "GET /extensions/1001/secret": { status: 200, body: { number: "1001", password: "RevealedPass1234567" } },
    "POST /extensions/1001/regenerate-secret": { status: 200, body: { number: "1001", password: "BrandNewPass1234567" } },
    "POST /extensions/import": (_init, url) => {
      const dry = url.searchParams.get("dry_run") === "true";
      if (dry && importErrors) {
        return {
          status: 200,
          body: {
            dry_run: true,
            total_rows: 2,
            valid_rows: 1,
            created: 0,
            errors: [{ row: 2, field: "number", code: "extension.exists", message: "exists" }],
          },
        };
      }
      if (!dry) db.set("1050", ext("1050", "Imported"));
      return {
        status: 200,
        body: { dry_run: dry, total_rows: 1, valid_rows: 1, created: dry ? 0 : 1, errors: [] },
      };
    },
  });
  return { db, calls };
}

let importErrors = false;

/** Opens the panel of an extension from the list. */
async function openPanel(number: string) {
  await userEvent.click(await screen.findByTestId(`ext-${number}`));
  return screen.findByTestId("ext-panel");
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Extensions page", () => {
  beforeEach(async () => {
    importErrors = false;
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("lists extensions with live status, and operator gets no actions", async () => {
    backend(OPERATOR);
    renderAt("/extensions");
    const row = await screen.findByTestId("ext-1001");
    await waitFor(() => expect(row).toHaveTextContent(en["extensions.state.online"]));
    expect(row).toHaveTextContent("Yealink");
    expect(screen.getByTestId("ext-1002")).toHaveTextContent(en["extensions.state.offline"]);
    expect(screen.queryByRole("button", { name: en["extensions.create"] })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en["import.open"] })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en["common.delete"] })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: en["extensions.exportSecrets"] })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: en["extensions.export"] })).toBeInTheDocument();
  });

  it("switches the second call off for one extension", async () => {
    const { db } = backend(ADMIN);
    renderAt("/extensions");
    await screen.findByTestId("ext-1002");
    const panel = await openPanel("1002");
    expect(panel).toHaveTextContent(en["callWaiting.default"]);
    await userEvent.click(within(panel).getByRole("button", { name: en["common.edit"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["extensions.form.callWaiting"]), "off");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(db.get("1002")).toMatchObject({ call_waiting: "off" });
  });

  it("limits who may call one extension", async () => {
    const { db } = backend(ADMIN);
    renderAt("/extensions");
    const panel = await openPanel("1002");
    expect(panel).toHaveTextContent(en["callers.rule"] + en["callers.rule.all"]);
    await userEvent.click(within(panel).getByRole("button", { name: en["common.edit"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["callers.rule"]), "chosen");
    // It is in a queue: said before saving.
    expect(await within(dialog).findByText(/This extension is in a queue \(Support\)/)).toBeInTheDocument();
    await within(dialog).findByRole("option", { name: "1001 · Reception" });
    await userEvent.selectOptions(within(dialog).getByLabelText(en["callers.other"]), "extension");
    await userEvent.click(within(dialog).getByRole("button", { name: en["callers.allowIt"] }));
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(db.get("1002")).toMatchObject({
      callers: { extensions: ["1001"], groups: [], other: { type: "extension", target: "1001" }, outside: null },
    });
    const after = await openPanel("1002");
    await waitFor(() => expect(after).toHaveTextContent(en["callers.allowed"] + "1001 · Reception"));
    expect(after).toHaveTextContent(en["callers.outside"] + en["callers.outside.same"]);
  });

  it("edits the call permission and the outside caller ID", async () => {
    const { db } = backend(ADMIN);
    renderAt("/extensions");
    const row = await screen.findByTestId("ext-1002");
    expect(row).toHaveTextContent(en["permission.national"]);
    await userEvent.click(within(await openPanel("1002")).getByRole("button", { name: en["common.edit"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["extensions.form.permission"]), "international");
    const cid = within(dialog).getByLabelText(en["extensions.form.callerId"]);
    await userEvent.type(cid, "12a");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["common.callerIdInvalid"])).toBeInTheDocument();
    await userEvent.clear(cid);
    await userEvent.type(cid, "02155550002");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(db.get("1002")).toMatchObject({ call_permission: "international", outbound_caller_id: "02155550002" });
  });

  it("shows what is known about one extension, also when a link names it", async () => {
    const many = Array.from({ length: 30 }, (_, i) => ext(String(1001 + i), `User ${i}`));
    backend(OPERATOR, many);
    renderAt("/extensions?n=1030");
    // Not on the first page of the list.
    const far = await screen.findByTestId("ext-panel");
    await waitFor(() => expect(far).toHaveTextContent("User 29"));
    expect(far).toHaveTextContent(en["extensions.panel.nothing"]);

    const panel = await openPanel("1001");
    expect(window.location.search).toBe("?n=1001");
    expect(within(panel).getByRole("heading", { level: 2 })).toHaveFocus();
    expect(panel).toHaveTextContent("192.168.1.50:5060");
    expect(panel).toHaveTextContent("3 ms");
    await waitFor(() => expect(panel).toHaveTextContent("T46U"));
    expect(panel).toHaveTextContent("00:11:22:33:44:55");
    expect(within(panel).getByRole("link", { name: "Sales" })).toHaveAttribute("href", "/queues");
    expect(panel).toHaveTextContent(en["extensions.panel.none"]);
    expect(within(panel).getByRole("link", { name: en["extensions.panel.report"] })).toHaveAttribute(
      "href",
      "/reports/extensions?n=1001",
    );
    for (const name of [en["common.edit"], en["common.delete"], en["extensions.password"]])
      expect(within(panel).queryByRole("button", { name })).not.toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByTestId("ext-panel")).not.toBeInTheDocument());
    expect(within(screen.getByTestId("ext-1001")).getByRole("button")).toHaveFocus();
  });

  it("searches", async () => {
    backend(ADMIN);
    renderAt("/extensions");
    await screen.findByTestId("ext-1002");
    await userEvent.type(screen.getByPlaceholderText(en["extensions.search"]), "sales");
    await waitFor(() => expect(screen.queryByTestId("ext-1001")).not.toBeInTheDocument());
    expect(screen.getByTestId("ext-1002")).toBeInTheDocument();
  });

  it("pages through many extensions", async () => {
    const many = Array.from({ length: 30 }, (_, i) => ext(String(1100 + i), `User ${i}`));
    backend(ADMIN, many);
    renderAt("/extensions");
    await screen.findByTestId("ext-1100");
    expect(screen.queryByTestId("ext-1125")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en["common.next"] }));
    expect(await screen.findByTestId("ext-1125")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 2")).toBeInTheDocument();
  });

  it("admin creates an extension and sees its password once", async () => {
    const { db } = backend(ADMIN);
    renderAt("/extensions");
    await userEvent.click(await screen.findByRole("button", { name: en["extensions.create"] }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["extensions.form.numberInvalid"])).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(en["extensions.number"]), "1001");
    await userEvent.type(within(dialog).getByLabelText(en["extensions.name"]), "Dup");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(en["errors.extension.exists"]);

    await userEvent.clear(within(dialog).getByLabelText(en["extensions.number"]));
    await userEvent.type(within(dialog).getByLabelText(en["extensions.number"]), "1011");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(await screen.findByTestId("secret")).toHaveTextContent("GeneratedPass1234567");
    expect(db.has("1011")).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: en["common.done"] }));
    expect(await screen.findByTestId("ext-1011")).toBeInTheDocument();
  });

  it("admin edits, reveals, regenerates and deletes", async () => {
    const { db, calls } = backend(ADMIN);
    renderAt("/extensions");
    await userEvent.click(within(await openPanel("1002")).getByRole("button", { name: en["common.edit"] }));
    const name = within(screen.getByRole("dialog")).getByLabelText(en["extensions.name"]);
    await userEvent.clear(name);
    await userEvent.type(name, "Sales team");
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(db.get("1002")?.display_name).toBe("Sales team");

    await userEvent.click(
      within(await openPanel("1001")).getByRole("button", { name: en["extensions.password"] }),
    );
    expect(await screen.findByTestId("secret")).toHaveTextContent("RevealedPass1234567");
    await userEvent.click(screen.getByRole("button", { name: en["extensions.regenerate"] }));
    expect(calls).not.toContain("POST /extensions/1001/regenerate-secret");
    const confirm = screen.getAllByRole("button", { name: en["extensions.regenerate"] });
    await userEvent.click(confirm[0]);
    await waitFor(() => expect(screen.getByTestId("secret")).toHaveTextContent("BrandNewPass1234567"));
    await userEvent.click(screen.getByRole("button", { name: en["common.done"] }));

    await userEvent.click(
      within(await openPanel("1002")).getByRole("button", { name: en["common.delete"] }),
    );
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: en["common.delete"] }));
    await waitFor(() => expect(screen.queryByTestId("ext-1002")).not.toBeInTheDocument());
    expect(db.has("1002")).toBe(false);
    // The router changes the address a moment later.
    await waitFor(() => expect(screen.queryByTestId("ext-panel")).not.toBeInTheDocument());
  });

  it("imports CSV only after a clean dry run", async () => {
    importErrors = true;
    const { calls } = backend(ADMIN);
    renderAt("/extensions");
    await userEvent.click(await screen.findByRole("button", { name: en["import.open"] }));
    const dialog = screen.getByRole("dialog");
    const file = new File(["number,display_name\n1050,Imported\n1001,Dup\n"], "x.csv", { type: "text/csv" });
    await userEvent.upload(within(dialog).getByLabelText(en["import.file"]), file);
    const report = await within(dialog).findByTestId("import-report");
    expect(report).toHaveTextContent(en["errors.extension.exists"]);
    const importBtn = within(dialog).getByRole("button", { name: /Import 1 extension/ });
    expect(importBtn).toBeDisabled();
    expect(calls.filter((c) => c.includes("dry_run=false"))).toHaveLength(0);

    importErrors = false;
    await userEvent.upload(within(dialog).getByLabelText(en["import.file"]), file);
    await waitFor(() => expect(within(dialog).getByRole("button", { name: /Import 1 extension/ })).toBeEnabled());
    await userEvent.click(within(dialog).getByRole("button", { name: /Import 1 extension/ }));
    expect(await within(dialog).findByRole("status")).toHaveTextContent("1 extension was created");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.done"] }));
    expect(await screen.findByTestId("ext-1050")).toBeInTheDocument();
  });

  it("keeps focus in the form while the list refreshes", async () => {
    backend(ADMIN);
    renderAt("/extensions");
    await userEvent.click(await screen.findByRole("button", { name: en["extensions.create"] }));
    const name = within(screen.getByRole("dialog")).getByLabelText(en["extensions.name"]);
    await userEvent.click(name);
    await userEvent.type(name, "Rec");
    expect(name).toHaveFocus();
    // Something was typed: it asks before that is lost.
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: en["unsaved.stay"] }));
    expect(name).toHaveValue("Rec");
    await userEvent.click(name);
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: en["unsaved.leave"] }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("says that changes are not saved, and asks before another extension is opened", async () => {
    const { db } = backend(ADMIN);
    renderAt("/extensions");
    await userEvent.click(within(await openPanel("1002")).getByRole("button", { name: en["common.edit"] }));
    const form = screen.getByTestId("form-panel");
    expect(within(form).getByRole("status")).toBeEmptyDOMElement();
    const on = within(form).getByRole("switch", { name: en["extensions.form.enabled"] });
    expect(on).toHaveAccessibleDescription(en["extensions.form.enabledHelp"]);
    await userEvent.click(on);
    expect(within(form).getByRole("status")).toHaveTextContent(en["unsaved.short"]);
    // Back as it was: nothing to save.
    await userEvent.click(on);
    expect(within(form).getByRole("status")).toBeEmptyDOMElement();

    await userEvent.click(on);
    await userEvent.click(screen.getByTestId("ext-1001"));
    await userEvent.click(screen.getByRole("button", { name: en["unsaved.stay"] }));
    expect(on).not.toBeChecked();
    await userEvent.click(screen.getByTestId("ext-1001"));
    await userEvent.click(screen.getByRole("button", { name: en["unsaved.leave"] }));
    await waitFor(() => expect(screen.getByTestId("ext-panel")).toHaveTextContent("1001"));
    expect(screen.queryByTestId("form-panel")).not.toBeInTheDocument();
    expect(db.get("1002")).toMatchObject({ enabled: true });
  });

  it("closes the form without a question when nothing was changed", async () => {
    backend(ADMIN);
    renderAt("/extensions");
    await userEvent.click(within(await openPanel("1002")).getByRole("button", { name: en["common.edit"] }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByTestId("ext-panel")).toHaveTextContent("1002");
  });

  it("works in Persian", async () => {
    backend(ADMIN);
    await act(() => i18n.changeLanguage("fa"));
    renderAt("/extensions");
    expect(await screen.findByRole("heading", { name: fa["extensions.title"] })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: fa["extensions.create"] })).toBeInTheDocument();
    expect(document.documentElement.dir).toBe("rtl");
  });
});

describe("validateExtension", () => {
  it("mirrors the API rules", () => {
    expect(validateExtension({ number: "1011", display_name: "Reception" })).toEqual({});
    expect(validateExtension({ number: "0101", display_name: "x" }).number).toBeDefined();
    expect(validateExtension({ number: "10a", display_name: "x" }).number).toBeDefined();
    expect(validateExtension({ display_name: "" }).display_name).toBeDefined();
    expect(validateExtension({ display_name: "a<b" }).display_name).toBeDefined();
    expect(validateExtension({ display_name: "x", password: "short1" }).password).toBeDefined();
    expect(validateExtension({ display_name: "x", password: "abcdefghijklmnop" }).password).toBeDefined();
    expect(validateExtension({ display_name: "x", password: "abcdefghijklmno1" })).toEqual({});
  });
});

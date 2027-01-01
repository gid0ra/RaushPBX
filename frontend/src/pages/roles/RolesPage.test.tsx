import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import source from "../../../../backend/src/rpbx/permissions.py?raw";
import en from "../../../locales/en.json";
import { levelOf, SECRETS, SECTION_NAMES, setLevel, setRight, SYSTEM } from "../../api/roles";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const NOW = "2026-12-23T00:00:00Z";
const role = (key: string, permissions: string[], more: object = {}) => ({
  key, name: key, note: "", fixed: false, permissions, users: 0, may_change: true, created_at: NOW, updated_at: NOW, ...more,
});
const ONLY_ADMIN = ["backups.restore", "recordings.settings", "recordings.listen", "recordings.download", "recordings.delete"];
const GRANTABLE = ADMIN.permissions.filter((p) => !ONLY_ADMIN.includes(p));
const DESK = role("r1", ["dashboard.view", "queues.view", "queues.manage", "voicemail.view", "voicemail.listen"], { name: "Front desk", note: "Mornings", users: 2 });

function backend(me: object = ADMIN, grantable: string[] = GRANTABLE) {
  const sent: { key: string; body: { name: string; note: string; permissions: string[] } }[] = [];
  const save = (key: string) => (init?: RequestInit) => {
    sent.push({ key, body: JSON.parse(String(init?.body)) });
    return { status: 200, body: DESK };
  };
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /roles": {
      status: 200,
      body: {
        roles: [
          role("admin", ADMIN.permissions, { fixed: true, may_change: false, users: 1 }),
          role("operator", OPERATOR.permissions, { fixed: true, may_change: false }),
          DESK,
        ],
        grantable,
      },
    },
    "POST /roles": save("POST"),
    "PUT /roles/r1": save("PUT"),
    "DELETE /roles/r1": { status: 409, body: { error: { code: "role.in_use", message: "" } } },
  });
  return { sent, calls };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}
const level = (section: string, name: string) => within(screen.getByTestId(`section-${section}`)).getByRole("radio", { name });

beforeEach(async () => {
  initI18n();
  await act(() => i18n.changeLanguage("en"));
});

describe("Roles page", () => {
  it("lists what each role may do", async () => {
    backend();
    renderAt("/system/roles");
    const desk = await screen.findByTestId("role-r1");
    expect(desk).toHaveTextContent("Front desk");
    expect(desk).toHaveTextContent("Changes: Queues");
    expect(desk).toHaveTextContent("Sees: Dashboard, Voicemail");
    expect(desk).toHaveTextContent(en["roles.right.voicemail.listen"]);
    const admin = screen.getByTestId("role-admin");
    expect(admin).toHaveTextContent(en["roles.access.admin"]);
    expect(within(admin).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(admin).queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("makes a role from sections and rights", async () => {
    const { sent } = backend();
    renderAt("/system/roles");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Add role" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText(en["errors.role.empty"])).toBeInTheDocument();
    await user.type(screen.getByLabelText("Role"), "Night");
    await user.click(level("queues", "Change"));
    await user.click(screen.getByRole("switch", { name: en["roles.right.trunks.secrets"] }));
    expect(level("trunks", "See")).toBeChecked();
    await user.click(screen.getByRole("switch", { name: en["roles.right.system.update"] }));
    expect(screen.getByRole("switch", { name: en["roles.right.settings.view"] })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].body.name).toBe("Night");
    expect([...sent[0].body.permissions].sort()).toEqual(
      ["queues.manage", "queues.view", "settings.view", "system.update", "trunks.secrets", "trunks.view"],
    );
  });

  it("copies the admin role without what only an admin may do", async () => {
    const { sent } = backend();
    renderAt("/system/roles");
    const user = userEvent.setup();
    await user.click(within(await screen.findByTestId("role-admin")).getByRole("button", { name: "Copy" }));
    expect(screen.getByText(en["roles.copyOfAdmin"])).toBeInTheDocument();
    await user.type(screen.getByLabelText("Role"), "Deputy");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect([...sent[0].body.permissions].sort()).toEqual([...GRANTABLE].sort());
  });

  it("changes a role and says why one cannot be deleted", async () => {
    const { sent } = backend();
    renderAt("/system/roles");
    const user = userEvent.setup();
    const row = await screen.findByTestId("role-r1");
    await user.click(within(row).getByRole("button", { name: "Edit" }));
    expect(level("queues", "Change")).toBeChecked();
    await user.click(level("voicemail", "Nothing"));
    expect(screen.getByRole("switch", { name: en["roles.right.voicemail.listen"] })).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ key: "PUT", body: { name: "Front desk", note: "Mornings", permissions: ["dashboard.view", "queues.view", "queues.manage"] } });
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(en["errors.role.in_use"])).toBeInTheDocument();
  });

  it("offers only what the user may give", async () => {
    backend({ ...ADMIN, role: "r9", permissions: ["users.manage", "queues.view"] }, ["users.manage", "queues.view"]);
    renderAt("/system/roles");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Add role" }));
    expect(screen.queryByTestId("section-trunks")).toBeNull();
    expect(within(screen.getByTestId("section-queues")).getAllByRole("radio")).toHaveLength(2);
    expect(screen.getAllByRole("switch")).toHaveLength(1);
  });
});

describe("The panel for a role of one's own", () => {
  const own = (...permissions: string[]) => ({ ...OPERATOR, role: "r1", role_name: "Front desk", permissions });

  it("begins with the first page of the role, and names it", async () => {
    backend(own("queues.view"));
    renderAt("/");
    await waitFor(() => expect(window.location.pathname).toBe("/queues"));
    expect(await screen.findByText("Front desk")).toBeInTheDocument();
  });

  it("shows no access for a page opened by its address", async () => {
    const { calls } = backend(own("queues.view"));
    renderAt("/system/roles");
    expect(await screen.findByText(en["noAccess.text"])).toBeInTheDocument();
    expect(calls).not.toContain("GET /roles");
  });

  it("asks again what the role may do when the API refuses", async () => {
    const calls = fakeApi({
      "GET /auth/me": { status: 200, body: own("users.manage") },
      "GET /roles": { status: 403, body: { error: { code: "auth.forbidden" } } },
    });
    renderAt("/system/roles");
    await waitFor(() => expect(calls.filter((c) => c === "GET /auth/me")).toHaveLength(2));
  });
});

describe("Secrets", () => {
  const EXT = {
    number: "1001", display_name: "Reception", enabled: true, call_permission: "national", outbound_caller_id: null,
    call_waiting: "default", recording: "default", voicemail: true, created_at: NOW, updated_at: NOW,
  };
  const as = (...permissions: string[]) =>
    fakeApi({
      "GET /auth/me": { status: 200, body: { ...OPERATOR, role: "r1", role_name: "Desk", permissions } },
      "GET /extensions": { status: 200, body: { items: [EXT], total: 1, page: 1, page_size: 50 } },
      "GET /voicemail/mailboxes": { status: 200, body: [{ number: "1001", display_name: "Reception", new: 1, old: 0 }] },
      "GET /voicemail": { status: 200, body: [{ number: "1001", display_name: "Reception", new: 1, old: 0 }] },
      "GET /voicemail/1001/messages": {
        status: 200,
        body: [{ id: "a", folder: "new", received_at: NOW, caller_number: "1002", caller_name: null, duration_seconds: 5 }],
      },
    });

  it("changing an extension does not show its passwords", async () => {
    as("extensions.view", "extensions.manage");
    renderAt("/extensions?n=1001");
    const panel = await screen.findByTestId("ext-panel");
    await userEvent.setup().click(await within(panel).findByRole("button", { name: "Edit" }));
    const form = await screen.findByTestId("form-panel");
    expect(within(form).getByLabelText(en["extensions.form.voicemail"])).toBeChecked();
    expect(within(form).queryByLabelText(en["extensions.form.pin"])).toBeNull();
    expect(within(form).queryByLabelText(en["recordings.rule"])).toBeNull();
    expect(screen.queryByRole("link", { name: en["extensions.exportSecrets"] })).toBeNull();
  });

  it("seeing the passwords does not change the extension", async () => {
    as("extensions.view", "extensions.secrets");
    renderAt("/extensions?n=1001");
    const panel = await screen.findByTestId("ext-panel");
    expect(await within(panel).findByRole("button", { name: en["extensions.password"] })).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(panel).queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("deleting voicemail is not listening to it", async () => {
    as("voicemail.view", "voicemail.manage");
    const { container } = renderAt("/voicemail");
    await userEvent.setup().click(await screen.findByRole("button", { name: en["voicemail.open"] }));
    const message = await screen.findByTestId("message-a");
    expect(within(message).getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(container.querySelector("audio")).toBeNull();
  });
});

describe("Rights", () => {
  it("seeing comes with changing, and goes with nothing", () => {
    expect(setLevel([], "queues", "manage")).toEqual(["queues.view", "queues.manage"]);
    expect(levelOf(setLevel(["queues.view", "queues.manage"], "queues", "view"), "queues")).toBe("view");
    expect(setLevel(["trunks.view", "trunks.secrets"], "trunks", "none")).toEqual([]);
    expect(setRight(["trunks.view"], "trunks.secrets", true)).toEqual(["trunks.view", "trunks.secrets"]);
  });

  it("knows every permission of the API", () => {
    const named = [...source.matchAll(/^\s+"([a-z]+\.[a-z]+)",/gm)].map((m) => m[1]);
    expect(named.length).toBeGreaterThan(10);
    const shown: string[] = [...SECRETS, ...SYSTEM, ...ONLY_ADMIN, "dashboard.view", "reports.view", "reports.manage"];
    expect(named.filter((p) => !shown.includes(p))).toEqual([]);
    const areas = [...source.slice(0, source.indexOf("VIEW =")).matchAll(/^ {4}"([a-z]+)",/gm)].map((m) => m[1]);
    expect([...areas, "dashboard", "reports"].sort()).toEqual([...SECTION_NAMES].sort());
  });
});

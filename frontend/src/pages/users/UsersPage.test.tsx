import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const SECRET = "made-by-the-panel-1";
const person = (id: number, username: string, more: object = {}) => ({
  id, username, role: "operator", role_name: null, is_active: true, must_change_password: false,
  created_at: "2026-12-23T00:00:00Z", last_login_at: null, own: false, may_change: true, ...more,
});
const NORA = person(3, "nora", { role: "r1", role_name: "Front desk", must_change_password: true });

/** `confirm`: the API wants the user's own password first. */
function backend({ confirm = false } = {}) {
  let sure = !confirm;
  const sent: [string, unknown][] = [];
  const route = (key: string, reply: { status: number; body?: unknown }, dangerous = true) => ({
    [key]: (init?: RequestInit) => {
      if (dangerous && !sure) return { status: 403, body: { error: { code: "auth.confirm_password" } } };
      sent.push([key, init?.body ? JSON.parse(String(init.body)) : null]);
      return reply;
    },
  });
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: ADMIN },
    "GET /users": {
      status: 200,
      body: {
        users: [person(1, "admin", { role: "admin", own: true, may_change: false }), person(2, "oper"), NORA],
        roles: [{ key: "admin", name: null }, { key: "operator", name: null }, { key: "r1", name: "Front desk" }],
      },
    },
    "POST /auth/confirm": (init) => {
      if (JSON.parse(String(init?.body)).password !== "mine") return { status: 422, body: { error: { code: "auth.wrong_password" } } };
      sure = true;
      return { status: 204 };
    },
    ...route("POST /users", { status: 201, body: { user: person(4, "ali"), password: SECRET } }),
    ...route("PUT /users/2/role", { status: 200, body: {} }),
    ...route("PUT /users/2/active", { status: 200, body: {} }, false),
    ...route("POST /users/2/password", { status: 200, body: { user: person(2, "oper"), password: SECRET } }),
    ...route("DELETE /users/2", { status: 204 }),
  });
  return { sent, calls };
}

async function open() {
  window.history.pushState({}, "", "/system/users");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  const row = await screen.findByTestId("user-oper");
  return { user: userEvent.setup(), row };
}

beforeEach(async () => {
  initI18n();
  await act(() => i18n.changeLanguage("en"));
});

describe("Users page", () => {
  it("lists the users; nothing can be done to oneself", async () => {
    backend();
    await open();
    const nora = screen.getByTestId("user-nora");
    expect(nora).toHaveTextContent("Front desk");
    expect(nora).toHaveTextContent(en["users.mustChange"]);
    const own = screen.getByTestId("user-admin");
    expect(own).toHaveTextContent(en["users.own"]);
    expect(within(own).queryAllByRole("button")).toHaveLength(0);
  });

  it("makes a user and shows the password once", async () => {
    const { sent } = backend();
    const { user } = await open();
    await user.click(screen.getByRole("button", { name: en["users.create"] }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText(en["errors.user.invalid_username"])).toBeInTheDocument();
    expect(screen.getByText(en["users.roleNeeded"])).toBeInTheDocument();
    await user.type(screen.getByLabelText(en["users.field.username"]), "Ali");
    await user.selectOptions(screen.getByLabelText(en["users.field.role"]), "Operator");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByTestId("secret")).toHaveTextContent(SECRET);
    expect(sent).toEqual([["POST /users", { username: "ali", role: "operator" }]]);
    await user.click(screen.getAllByRole("button", { name: "Close" })[0]);
    expect(screen.queryByText(SECRET)).toBeNull();
  });

  it("asks for one's own password before a dangerous change, then makes it", async () => {
    const { sent } = backend({ confirm: true });
    const { user, row } = await open();
    await user.click(within(row).getByRole("button", { name: en["users.newPassword"] }));
    await user.click(screen.getByRole("button", { name: en["users.newPasswordGo"] }));
    const field = await screen.findByLabelText(en["confirm.password"]);
    await user.type(field, "wrong{Enter}");
    expect(await screen.findByText(en["errors.auth.wrong_password"])).toBeInTheDocument();
    expect(sent).toEqual([]);
    await user.clear(field);
    await user.type(field, "mine{Enter}");
    expect(await screen.findByTestId("secret")).toHaveTextContent(SECRET);
    expect(sent).toEqual([["POST /users/2/password", null]]);
  });

  it("changes nothing when the question is closed", async () => {
    const { sent } = backend({ confirm: true });
    const { user, row } = await open();
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await screen.findByLabelText(en["confirm.password"]);
    await user.keyboard("{Escape}");
    // Only the question is closed, and the dialog under it says what happened.
    expect(screen.queryByLabelText(en["confirm.password"])).toBeNull();
    expect(await screen.findByText(en["errors.auth.confirm_password"])).toBeInTheDocument();
    expect(sent).toEqual([]);
  });

  it("disables first and gives the role then; only what changed is sent", async () => {
    const { sent } = backend();
    const { user, row } = await open();
    await user.click(within(row).getByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("switch", { name: en["users.active"] }));
    await user.selectOptions(screen.getByLabelText(en["users.field.role"]), "Front desk");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByTestId("form-panel")).toBeNull());
    expect(sent).toEqual([
      ["PUT /users/2/active", { active: false }],
      ["PUT /users/2/role", { role: "r1" }],
    ]);
  });
});

describe("The first sign-in", () => {
  it("opens nothing before the user has chosen a password", async () => {
    let must = true;
    const sent: unknown[] = [];
    const calls = fakeApi({
      "GET /auth/me": () => ({ status: 200, body: { ...OPERATOR, must_change_password: must, permissions: must ? [] : OPERATOR.permissions } }),
      "PUT /auth/password": (init) => {
        sent.push(JSON.parse(String(init?.body)));
        must = false;
        return { status: 204 };
      },
      "GET /extensions": { status: 200, body: { items: [], total: 0 } },
    });
    window.history.pushState({}, "", "/extensions");
    render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
    expect(await screen.findByRole("heading", { name: en["password.firstTitle"] })).toBeInTheDocument();
    expect(calls).not.toContain("GET /extensions");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText(en["password.current"]), SECRET);
    await user.type(screen.getByLabelText(en["password.new"]), "Green-Kettle-47");
    await user.type(screen.getByLabelText(en["password.again"]), "Green-Kettle-47");
    await user.click(screen.getByRole("button", { name: en["password.save"] }));
    expect(await screen.findByRole("heading", { name: en["nav.extensions"] })).toBeInTheDocument();
    expect(sent).toEqual([{ current: SECRET, new: "Green-Kettle-47" }]);
  });
});

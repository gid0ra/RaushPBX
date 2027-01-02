import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { newRequestId } from "../../requestId";
import { ADMIN, fakeApi } from "../../test/fakeApi";

type Reply = { status: number; body?: unknown };
type Sent = Record<string, unknown> & { request_id: string; number: string };
const refuse = (code: string, status = 409): Reply => ({ status, body: { error: { code } } });
const PASSWORD = "made-by-the-panel-1";
const MAC = "c074ad000001";

const row = (number: string, name: string, department = "") => ({
  number, display_name: name, department, enabled: true, call_permission: "national", outbound_caller_id: null,
  call_waiting: "default", recording: "default", voicemail: false, created_at: "", updated_at: "",
});
const aPhone = (mac: string, vendor: string, model: string, number: string | null) => ({
  mac, vendor, model, extension: number, accounts: number ? [number] : [], max_accounts: 1, label: "", firmware: "",
  has_link: true, fetched_at: null, fetched_ip: null, web_password: null, settings_state: "never", old_extensions: [],
});

/** `answers`: what the setup answers first; after them it makes the extension. */
function backend({ me = ADMIN as object, answers = [] as Reply[], active = true as boolean | null, free = ["1003"] } = {}) {
  const sent: Sent[] = [];
  const list = [row("1001", "Reception", "Sales"), row("1002", "Workshop")];
  const phones = [aPhone("001ebe000003", "cisco-79xx", "7940", null), aPhone("c074ad000009", "yealink", "T46U", "1001")];
  const numbers = [...free];
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /extensions": () => ({ status: 200, body: { items: list, total: list.length, page: 1, page_size: 25 } }),
    "GET /status/extensions": { status: 200, body: { asterisk_state: "up", items: [] } },
    "GET /extensions/departments": { status: 200, body: ["Sales"] },
    "GET /extensions/free-number": () => ({
      status: 200,
      body: { number: (numbers.length > 1 ? numbers.shift() : numbers[0]) ?? null, lowest: 1000, highest: 1999 },
    }),
    "GET /phones": () => ({ status: 200, body: phones }),
    "GET /users": {
      status: 200,
      body: { users: [], roles: [{ key: "admin", name: null }, { key: "operator", name: null }, { key: "r1", name: "Front desk" }] },
    },
    "POST /auth/confirm": { status: 204 },
    "POST /extensions/setup": (init) => {
      const body = JSON.parse(String(init?.body)) as Sent & {
        new_phone?: { mac: string; vendor: string; model: string }; listed_phone?: string; user?: { username: string };
      };
      sent.push(body);
      const answer = answers.shift();
      if (answer) return answer;
      const made = row(body.number, String(body.display_name));
      list.push(made);
      if (body.new_phone) phones.push(aPhone(MAC, body.new_phone.vendor, body.new_phone.model, body.number));
      return {
        status: 201,
        body: {
          extension: made,
          phone: body.new_phone ? MAC : (body.listed_phone ?? null),
          user: body.user ? { username: body.user.username, password: PASSWORD } : null,
          repeated: false,
        },
      };
    },
    "GET /extensions/1003/active": { status: 200, body: { active } },
    [`GET /phones/${MAC}/provisioning`]: {
      status: 200,
      body: { url: "http://192.168.1.10:8485/p/token", file_name: "x", file_url: "x", fetched_at: null, fetched_ip: null },
    },
  });
  return { sent, calls };
}

async function start() {
  window.history.pushState({}, "", "/extensions");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  await userEvent.click(await screen.findByRole("button", { name: en["extensions.create"] }));
  return screen.getByTestId("form-panel");
}
const button = (name: string) => screen.getByRole("button", { name });
const next = () => userEvent.click(button(en["common.next"]));
const create = () => userEvent.click(button(en["extensions.new.go"]));
/** The list behind the form has a field for the department too. */
const field = (name: string) => within(screen.getByTestId("form-panel")).getByLabelText(name);
const current = (form: HTMLElement) => form.querySelector("[aria-current=step]")?.textContent;

/** To the review, with a name and the phone that is chosen. */
async function fill(phone?: string) {
  await userEvent.type(field(en["extensions.name"]), "Ali");
  await next();
  await waitFor(() => expect(field(en["extensions.new.number"])).toHaveValue("1003"));
  await next();
  if (phone) await userEvent.selectOptions(field(en["extensions.new.step.phone"]), phone);
}

beforeEach(async () => {
  initI18n();
  await act(() => i18n.changeLanguage("en"));
});

it("makes everything with one request, after the last button", async () => {
  const { sent, calls } = backend();
  const form = await start();
  expect(current(form)).toBe("1. Person");
  // A step is checked before the next one.
  await next();
  const name = field(en["extensions.name"]);
  expect(name).toHaveFocus();
  expect(name).toHaveAccessibleDescription(en["extensions.form.nameInvalid"]);
  await userEvent.type(name, "Ali Karimi");
  await userEvent.type(field(en["extensions.department"]), "Sales");
  await userEvent.click(screen.getByRole("switch", { name: en["extensions.new.access"] }));
  await userEvent.type(field(en["users.field.username"]), "Ali");
  await next();
  // No role is chosen by itself, above all not admin.
  const role = field(en["users.field.role"]);
  expect(role).toHaveValue("");
  expect(role).toHaveAccessibleDescription(en["users.roleNeeded"]);
  await userEvent.selectOptions(role, "r1");
  await next();

  expect(current(form)).toBe("2. Extension");
  expect(screen.getByRole("heading", { name: "Step 2 of 4: Extension" })).toHaveFocus();
  const number = field(en["extensions.new.number"]);
  expect(number).toHaveValue("1003");
  await userEvent.clear(number);
  await userEvent.type(number, "1001");
  await next();
  expect(number).toHaveAccessibleDescription(en["errors.extension.exists"]);
  await userEvent.clear(number);
  await userEvent.type(number, "2000");
  expect(number).toHaveAccessibleDescription(en["errors.extension.out_of_range"]);
  await userEvent.clear(number);
  await userEvent.type(number, "1003");
  await userEvent.selectOptions(field(en["extensions.form.permission"]), "mobile");
  await userEvent.click(screen.getByRole("switch", { name: en["extensions.form.voicemail"] }));
  await next();

  await userEvent.selectOptions(field(en["extensions.new.step.phone"]), "Grandstream GXP1625");
  // The model is known: only what is missing is asked.
  expect(screen.queryByLabelText(en["phones.field.model"])).not.toBeInTheDocument();
  await userEvent.type(field(en["phones.field.mac"]), "C0:74:AD:00:00:01");
  await userEvent.keyboard("{Enter}");

  expect(current(form)).toBe("4. Review");
  for (const text of ["Ali Karimi", "Sales", "ali", "Front desk", "1003", en["permission.mobile"], "Grandstream GXP1625", "C0:74:AD:00:00:01"])
    expect(within(form).getByText(text)).toBeInTheDocument();
  expect(sent).toEqual([]);
  // Back to a step, with everything still there.
  await userEvent.click(button("Change: Person"));
  expect(field(en["extensions.name"])).toHaveValue("Ali Karimi");
  await next();
  await next();
  await next();
  await create();

  // First the password of the user, then how to connect this phone.
  const shown = await screen.findByRole("dialog", { name: /Password of/ });
  expect(shown).toHaveTextContent(PASSWORD);
  await userEvent.click(within(shown).getByRole("button", { name: en["common.done"] }));
  const guide = await screen.findByRole("dialog", { name: /C0:74:AD:00:00:01/ });
  expect(await within(guide).findByTestId("phone-link")).toHaveTextContent("http://192.168.1.10:8485/p/token");
  await waitFor(() => expect(within(guide).getByTestId("made")).toHaveTextContent(en["extensions.made.waiting"]));
  await userEvent.click(within(guide).getByRole("button", { name: en["common.done"] }));
  expect(await screen.findByTestId("ext-panel")).toHaveTextContent("Ali Karimi");
  expect(screen.queryByText(PASSWORD)).not.toBeInTheDocument();

  expect(sent).toHaveLength(1);
  expect(sent[0]).toEqual({
    request_id: expect.stringMatching(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/),
    number: "1003",
    display_name: "Ali Karimi",
    department: "Sales",
    call_permission: "mobile",
    voicemail: true,
    new_phone: { mac: "C0:74:AD:00:00:01", vendor: "grandstream", model: "GXP1625" },
    user: { username: "ali", role: "r1" },
  });
  expect(calls).not.toContain("POST /extensions");
}, 15_000);

it("opens the extension when the phone comes later, and says that it is not active yet", async () => {
  const { sent } = backend({ active: null });
  await start();
  await fill();
  expect(field(en["extensions.new.step.phone"])).toHaveValue("later");
  await next();
  expect(screen.queryByText(en["extensions.new.guideNote"])).not.toBeInTheDocument();
  await create();
  const panel = await screen.findByTestId("ext-panel");
  expect(within(panel).getByTestId("made")).toHaveTextContent("It will be active in a few seconds.");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(sent[0]).not.toHaveProperty("new_phone");
  expect(sent[0]).not.toHaveProperty("user");
});

it("offers the phones without an extension, and a softphone with its QR code", async () => {
  const { sent } = backend();
  await start();
  await fill();
  const select = field(en["extensions.new.step.phone"]);
  const waiting = within(select).getByRole("option", { name: /00:1E:BE:00:00:03/ });
  expect(within(select).queryByRole("option", { name: /C0:74:AD:00:00:09/ })).not.toBeInTheDocument();
  await userEvent.selectOptions(select, waiting);
  await next();
  await userEvent.click(button("Change: Phone"));
  expect(field(en["extensions.new.step.phone"])).toHaveValue("listed:001ebe000003");
  await userEvent.selectOptions(field(en["extensions.new.step.phone"]), "softphone");
  await next();
  await create();
  const guide = await screen.findByRole("dialog", { name: en["phones.softphoneTitle"] });
  expect(within(guide).getByLabelText(en["phones.field.extension"])).toHaveValue("1003");
  expect(sent[0]).not.toHaveProperty("listed_phone");
});

it("goes to the field that was refused; the rest stays, and the request keeps its id", async () => {
  const { sent } = backend({
    free: ["1002", "1003"],
    answers: [refuse("extension.exists"), refuse("phone.exists"), refuse("unknown", 500)],
  });
  const form = await start();
  await userEvent.type(field(en["extensions.name"]), "Ali");
  await next();
  await userEvent.clear(field(en["extensions.new.number"]));
  await userEvent.type(field(en["extensions.new.number"]), "1500");
  await next();
  await userEvent.selectOptions(field(en["extensions.new.step.phone"]), "Cisco 7940");
  await userEvent.type(field(en["phones.field.mac"]), "001EBE000004");
  await next();
  await create();
  // Somebody was faster: the next free number is there.
  await waitFor(() => expect(current(form)).toBe("2. Extension"));
  const number = field(en["extensions.new.number"]);
  expect(number).toHaveValue("1003");
  expect(number).toHaveFocus();
  expect(number).toHaveAccessibleDescription(en["extensions.new.taken"]);
  await next();
  expect(field(en["phones.field.mac"])).toHaveValue("001EBE000004");
  await next();
  await create();
  await waitFor(() => expect(current(form)).toBe("3. Phone"));
  const mac = field(en["phones.field.mac"]);
  expect(mac).toHaveAccessibleDescription(en["errors.phone.exists"]);
  await userEvent.type(mac, "{Backspace}5");
  expect(mac).not.toHaveAccessibleDescription(en["errors.phone.exists"]);
  await next();
  await create();
  expect(await within(form).findByRole("alert")).toHaveTextContent(en["errors.unknown"]);
  await create();
  await screen.findByTestId("ext-panel");
  expect(sent.map((s) => s.number)).toEqual(["1500", "1003", "1003", "1003"]);
  expect(new Set(sent.map((s) => s.request_id)).size).toBe(1);
});

it("sends one request for a double click, and asks for the own password when a user is made", async () => {
  const { sent } = backend({ answers: [refuse("auth.confirm_password", 403)] });
  await start();
  await userEvent.click(screen.getByRole("switch", { name: en["extensions.new.access"] }));
  await userEvent.type(field(en["users.field.username"]), "ali");
  await screen.findByRole("option", { name: "Front desk" });
  await userEvent.selectOptions(field(en["users.field.role"]), "operator");
  await fill();
  await next();
  await userEvent.dblClick(button(en["extensions.new.go"]));
  await userEvent.type(await screen.findByLabelText(en["confirm.password"]), "mine");
  expect(sent).toHaveLength(1);
  await userEvent.click(button(en["confirm.go"]));
  expect(await screen.findByText(PASSWORD)).toBeInTheDocument();
  expect(sent).toHaveLength(2);
  expect(sent[0]).toEqual(sent[1]);
});

it("says so when the first try had already made everything", async () => {
  const again = { extension: row("1003", "Ali"), phone: null, user: { username: "ali", password: null }, repeated: true };
  backend({ answers: [{ status: 200, body: again }] });
  await start();
  await fill();
  await next();
  await create();
  const dialog = await screen.findByRole("dialog", { name: /Password of/ });
  expect(dialog).toHaveTextContent(en["extensions.made.passwordLost"]);
  await userEvent.click(within(dialog).getByRole("button", { name: en["common.done"] }));
  expect(screen.getByTestId("made")).toHaveTextContent(en["extensions.made.repeated"]);
});

it("offers only what one may do, and asks before something typed is lost", async () => {
  const may = ["extensions.view", "extensions.manage", "phones.view"];
  const { calls } = backend({ me: { ...ADMIN, role: "r1", permissions: may } });
  await start();
  expect(screen.queryByRole("switch", { name: en["extensions.new.access"] })).not.toBeInTheDocument();
  await fill();
  expect(within(field(en["extensions.new.step.phone"])).getAllByRole("option")).toHaveLength(1);
  await next();
  expect(screen.queryByText(en["extensions.new.access"])).not.toBeInTheDocument();
  expect(calls).not.toContain("GET /users");
  await userEvent.click(button(en["common.close"]));
  await userEvent.click(button(en["unsaved.stay"]));
  expect(screen.getByTestId("form-panel")).toHaveTextContent("Ali");
  await userEvent.click(button(en["common.close"]));
  await userEvent.click(button(en["unsaved.leave"]));
  expect(screen.queryByTestId("form-panel")).not.toBeInTheDocument();
});

it("makes ids that differ", () => {
  expect(new Set(Array.from({ length: 50 }, newRequestId)).size).toBe(50);
});

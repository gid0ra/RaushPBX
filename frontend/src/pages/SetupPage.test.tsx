import { QueryClient } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import fa from "../../locales/fa.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ANON, fakeApi } from "../test/fakeApi";
import { contains } from "./NetworksSettings";

const PW = "a-long-password";
const VOICES = [
  { id: "asterisk-en", language: "en", names: { en: "Standard voice", fa: "صدای استاندارد" }, gender: null, preselected: true },
  { id: "fa-a", language: "fa", names: { en: "Voice A" }, gender: "male", preselected: false },
  { id: "fa-b", language: "fa", names: { en: "Voice B" }, gender: "female", preselected: true },
];

function open(path: string, state = { needed: true, language: null as string | null }, can_check_updates = true) {
  const bodies: Record<string, unknown>[] = [];
  let refuse = true;
  const calls = fakeApi({
    "GET /auth/me": ANON,
    "GET /setup": { status: 200, body: state },
    "GET /setup/voices": { status: 200, body: VOICES },
    "POST /setup/check": (init) =>
      JSON.parse(String(init?.body)).code === "ABCD-EFGH"
        ? {
            status: 200,
            body: { phone: ["192.0.2.0/24"], management: ["192.0.2.0/24"], your_address: "192.0.2.7", can_check_updates },
          }
        : { status: 403, body: { error: { code: "setup.wrong_code" } } },
    "POST /setup": (init) => {
      bodies.push(JSON.parse(String(init?.body)));
      if (refuse) {
        refuse = false;
        return { status: 422, body: { error: { code: "settings.invalid_timezone" } } };
      }
      return { status: 204 };
    },
  });
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  return { calls, bodies };
}

const next = () => userEvent.click(screen.getByRole("button", { name: en["common.next"] }));

it("knows whether an address is in a subnet", () => {
  expect(contains(["10.0.0.0/8"], "10.255.0.1")).toBe(true);
  expect(contains(["192.168.1.0/25", "203.0.113.9"], "192.168.1.200")).toBe(false);
  expect(contains(["192.168.1.0/25", "203.0.113.9"], "203.0.113.9")).toBe(true);
});

describe("Setup wizard", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("goes from the sign-in page through every step", async () => {
    const { calls, bodies } = open("/");
    const code = await screen.findByLabelText(en["setup.code"]);
    await next();
    expect(screen.getByText(en["setup.codeRequired"])).toBeInTheDocument();
    await userEvent.type(code, "wrong");
    await next();
    expect(await screen.findByRole("alert")).toHaveTextContent(en["errors.setup.wrong_code"]);
    await userEvent.clear(code);
    await userEvent.type(code, "ABCD-EFGH");
    await next();
    expect(await screen.findByRole("radio", { name: "Standard voice" })).toBeChecked();
    await next();

    await userEvent.type(await screen.findByLabelText(en["login.password"]), "short");
    await next();
    expect(screen.getByText(en["errors.setup.password_too_short"])).toBeInTheDocument();
    expect(screen.getByText(en["setup.passwordsDiffer"])).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText(en["login.password"]));
    await userEvent.type(screen.getByLabelText(en["login.password"]), PW);
    await userEvent.type(screen.getByLabelText(en["setup.passwordAgain"]), PW);
    await next();

    expect(screen.getByText(/192\.0\.2\.7/)).toBeInTheDocument();
    const phone = screen.getByLabelText(en["system.networks.phone"]);
    expect(phone).toHaveValue("192.0.2.0/24");
    await userEvent.type(phone, "\n198.51.100.0/24");
    const management = screen.getByLabelText(en["system.networks.management"]);
    await userEvent.clear(management);
    await userEvent.type(management, "198.51.100.0/24");
    expect(screen.getByRole("alert")).toHaveTextContent("192.0.2.7");
    await next();
    await userEvent.clear(management);
    await userEvent.type(management, "192.0.2.0/24");
    expect(screen.queryByRole("alert")).toBeNull();
    await next();

    const zone = screen.getByLabelText(en["hours.timezone"]);
    await userEvent.clear(zone);
    await userEvent.type(zone, "Asia/Tehran");
    await next();
    const finish = screen.getByRole("button", { name: en["setup.finish"] });
    await userEvent.click(finish);
    expect(screen.getByRole("alert")).toHaveTextContent(en["setup.updates.required"]);
    expect(bodies).toHaveLength(0);
    await userEvent.click(screen.getByRole("radio", { name: en["setup.updates.no"] }));
    await userEvent.click(finish);
    expect(await screen.findByRole("alert")).toHaveTextContent(en["errors.settings.invalid_timezone"]);
    await userEvent.click(finish);
    expect(await screen.findByRole("heading", { name: en["setup.doneTitle"] })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: en["login.submit"] })).toHaveAttribute("href", "/login");
    expect(bodies.at(-1)).toEqual({
      code: "ABCD-EFGH",
      language: "en",
      username: "admin",
      password: PW,
      phone: ["192.0.2.0/24", "198.51.100.0/24"],
      management: ["192.0.2.0/24"],
      timezone: "Asia/Tehran",
      voice: "asterisk-en",
      update_check: false,
    });
    expect(calls.filter((c) => c === "POST /setup")).toHaveLength(2);
  });

  it("does not ask about updates where the server cannot look for them", async () => {
    const { bodies } = open("/setup", undefined, false);
    await userEvent.type(await screen.findByLabelText(en["setup.code"]), "ABCD-EFGH");
    await next();
    await screen.findByRole("radio", { name: "Standard voice" });
    await next();
    await userEvent.type(await screen.findByLabelText(en["login.password"]), PW);
    await userEvent.type(screen.getByLabelText(en["setup.passwordAgain"]), PW);
    await next();
    await next();
    await userEvent.click(screen.getByRole("button", { name: en["setup.finish"] }));
    await screen.findByRole("alert");
    expect(bodies[0]).toMatchObject({ update_check: null });
  });

  it("offers the voice that goes with the language of the panel, until another is picked", async () => {
    open("/setup");
    await userEvent.type(await screen.findByLabelText(en["setup.code"]), "ABCD-EFGH");
    await next();
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: en["language.label"] }), "fa");
    expect(await screen.findByRole("radio", { name: "Voice B" })).toBeChecked();
    expect(screen.getByLabelText(fa["prompts.language"])).toHaveValue("fa");
    await userEvent.click(screen.getByRole("radio", { name: "Voice A" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: fa["language.label"] }), "en");
    expect(await screen.findByLabelText(en["prompts.language"])).toHaveValue("fa");
    expect(screen.getByRole("radio", { name: "Voice A" })).toBeChecked();
  });

  it("changes the language in the first step", async () => {
    open("/setup");
    await screen.findByLabelText(en["setup.code"]);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: en["language.label"] }), "fa");
    expect(await screen.findByLabelText(fa["setup.code"])).toBeInTheDocument();
  });

  it("is closed once the device is set up", async () => {
    open("/setup", { needed: false, language: null });
    expect(await screen.findByRole("heading", { name: en["login.title"] })).toBeInTheDocument();
  });

  it("a new browser starts in the language of the device", async () => {
    localStorage.clear();
    open("/login", { needed: false, language: "fa" });
    expect(await screen.findByRole("heading", { name: fa["login.title"] })).toBeInTheDocument();
  });

  it("a language chosen in this browser stays", async () => {
    localStorage.setItem("rpbx.lang", "en");
    const { calls } = open("/login", { needed: false, language: "fa" });
    await screen.findByRole("heading", { name: en["login.title"] });
    expect(calls).toContain("GET /setup");
    expect(i18n.language).toBe("en");
  });

  it("takes everything from a backup and says why it did not work", async () => {
    const name = "raushpbx-20270101-030000.tar.gz.age";
    const free = { needed: true, language: null, restoring: false, restore_error: null as string | null };
    let state: Record<string, unknown> = free;
    let tries = 0;
    const codes: unknown[] = [];
    fakeApi({
      "GET /auth/me": ANON,
      "GET /setup": () => {
        const body = state;
        if (state.restoring) state = tries === 1 ? { ...free, restore_error: "backup.newer" } : { ...free, needed: false };
        return { status: 200, body };
      },
      "POST /setup/check": { status: 200, body: { phone: [], management: [], your_address: null } },
      "POST /setup/backup": (init, url) => {
        codes.push((init?.headers as Record<string, string>)["X-Setup-Code"], url.searchParams.get("name"));
        return { status: 200, body: { name } };
      },
      "POST /setup/restore": (init) => {
        expect(JSON.parse(String(init?.body))).toEqual({ code: "ABCD-EFGH", name, passphrase: "secret words" });
        tries += 1;
        state = { ...free, restoring: true };
        return { status: 202 };
      },
    });
    window.history.pushState({}, "", "/setup");
    render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
    await userEvent.type(await screen.findByLabelText(en["setup.code"]), "ABCD-EFGH");
    await next();
    await userEvent.click(await screen.findByRole("button", { name: en["setup.restore.title"] }));
    const start = screen.getByRole("button", { name: en["system.backup.restore.button"] });
    expect(start).toBeDisabled();
    await userEvent.upload(screen.getByLabelText(en["setup.restore.file"]), new File(["x"], name));
    await userEvent.type(screen.getByLabelText(en["system.backup.restore.passphrase"]), "secret words");
    await userEvent.click(start);
    expect(codes).toEqual(["ABCD-EFGH", name]);
    expect(await screen.findByText(en["errors.backup.newer"], {}, { timeout: 4000 })).toBeInTheDocument();
    await userEvent.click(start);
    expect(await screen.findByText(en["setup.restore.done"], {}, { timeout: 4000 })).toBeInTheDocument();
  }, 15000);
});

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

function open(path: string, state = { needed: true, language: null as string | null }) {
  const bodies: Record<string, unknown>[] = [];
  let refuse = true;
  const calls = fakeApi({
    "GET /auth/me": ANON,
    "GET /setup": { status: 200, body: state },
    "POST /setup/check": (init) =>
      JSON.parse(String(init?.body)).code === "ABCD-EFGH"
        ? {
            status: 200,
            body: { phone: ["192.0.2.0/24"], management: ["192.0.2.0/24"], your_address: "192.0.2.7" },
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
    const finish = screen.getByRole("button", { name: en["setup.finish"] });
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
    });
    expect(calls.filter((c) => c === "POST /setup")).toHaveLength(2);
  });

  it("changes the language in the first step", async () => {
    open("/setup");
    await screen.findByLabelText(en["setup.code"]);
    await userEvent.selectOptions(screen.getAllByLabelText(en["language.label"]).at(-1)!, "fa");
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
});

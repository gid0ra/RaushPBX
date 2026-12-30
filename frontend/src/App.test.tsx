import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../locales/en.json";
import fa from "../locales/fa.json";
import { App } from "./App";
import i18n, { initI18n } from "./i18n";
import { ADMIN, ANON, fakeApi, HEALTH, OPERATOR } from "./test/fakeApi";

function renderApp(path = "/") {
  window.history.pushState({}, "", path);
  return render(
    <App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />,
  );
}

const STATUS = {
  status: 200,
  body: {
    asterisk: { state: "up", version: "24.0.0", started_at: null, last_reload_at: null },
    extensions: { total: 2, enabled: 2, online: 1 },
  },
};

describe("App", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
    document.documentElement.className = "";
  });

  it("sends anonymous users to the login page and back after signing in", async () => {
    let signedIn = false;
    const calls = fakeApi({
      "GET /auth/me": () => (signedIn ? { status: 200, body: ADMIN } : ANON),
      "POST /auth/login": (init) => {
        const body = JSON.parse(String(init?.body));
        signedIn = body.username === "admin" && body.password === "right";
        return signedIn
          ? { status: 200, body: ADMIN }
          : { status: 401, body: { error: { code: "auth.invalid_credentials" } } };
      },
      "GET /health": HEALTH,
      "GET /status": STATUS,
    });
    renderApp("/system");
    expect(await screen.findByRole("heading", { name: en["login.title"] })).toBeInTheDocument();
    expect(window.location.search).toContain("next=%2Fsystem");

    // Client-side validation
    await userEvent.click(screen.getByRole("button", { name: en["login.submit"] }));
    expect(screen.getByText(en["login.usernameRequired"])).toBeInTheDocument();
    expect(screen.getByText(en["login.passwordRequired"])).toBeInTheDocument();
    expect(calls.filter((c) => c.startsWith("POST"))).toHaveLength(0);

    // Wrong password: translated server error
    await userEvent.type(screen.getByLabelText(en["login.username"]), "admin");
    await userEvent.type(screen.getByLabelText(en["login.password"]), "wrong");
    await userEvent.click(screen.getByRole("button", { name: en["login.submit"] }));
    expect(await screen.findByRole("alert")).toHaveTextContent(en["errors.auth.invalid_credentials"]);

    await userEvent.type(screen.getByLabelText(en["login.password"]), "right");
    await userEvent.click(screen.getByRole("button", { name: en["login.submit"] }));
    expect(await screen.findByRole("heading", { name: en["system.title"] })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/system");
  });

  it("admin sees the admin menu", async () => {
    fakeApi({ "GET /auth/me": { status: 200, body: ADMIN }, "GET /health": HEALTH });
    renderApp("/");
    expect(await screen.findByTestId("current-user")).toHaveTextContent("admin");
    expect(screen.getByRole("link", { name: en["nav.system"] })).toBeInTheDocument();
    expect(screen.getByText(en["role.admin"])).toBeInTheDocument();
  });

  it("operator does not see admin menus and gets 'no access' on admin URLs", async () => {
    const calls = fakeApi({
      "GET /auth/me": { status: 200, body: OPERATOR },
      "GET /health": HEALTH,
      "GET /status": STATUS,
    });
    renderApp("/system");
    expect(await screen.findByRole("heading", { name: en["noAccess.title"] })).toBeInTheDocument();
    expect(screen.getByTestId("current-user")).toHaveTextContent("oper");
    expect(screen.queryByRole("link", { name: en["nav.system"] })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: en["nav.dashboard"] })).toBeInTheDocument();
    expect(calls).not.toContain("GET /status");
  });

  it("an expired session leads back to login with a message", async () => {
    let alive = true;
    fakeApi({
      "GET /auth/me": () => (alive ? { status: 200, body: ADMIN } : ANON),
      "GET /health": HEALTH,
      "GET /status": () => (alive ? STATUS : ANON),
      "POST /asterisk/apply": ANON,
    });
    renderApp("/system");
    expect(await screen.findByRole("heading", { name: en["system.title"] })).toBeInTheDocument();
    alive = false;
    await userEvent.click(screen.getByRole("button", { name: en["system.apply"] }));
    expect(await screen.findByText(en["login.expired"])).toBeInTheDocument();
  });

  it("signs out", async () => {
    let signedIn = true;
    fakeApi({
      "GET /auth/me": () => (signedIn ? { status: 200, body: ADMIN } : ANON),
      "POST /auth/logout": () => {
        signedIn = false;
        return { status: 204 };
      },
      "GET /health": HEALTH,
    });
    renderApp("/");
    await userEvent.click(await screen.findByTestId("current-user"));
    await userEvent.click(screen.getByRole("button", { name: en["auth.logout"] }));
    await waitFor(() =>
      expect(screen.getByRole("heading", { name: en["login.title"] })).toBeInTheDocument(),
    );
    expect(window.location.pathname).toBe("/login");
    expect(window.location.search).toBe("");
    expect(screen.queryByTestId("current-user")).not.toBeInTheDocument();
    expect(screen.queryByText(en["login.expired"])).not.toBeInTheDocument();
  });

  it("stays signed in and says so when sign-out fails", async () => {
    fakeApi({
      "GET /auth/me": { status: 200, body: ADMIN },
      "POST /auth/logout": { status: 500, body: { error: { code: "internal" } } },
      "GET /health": HEALTH,
    });
    renderApp("/");
    await userEvent.click(await screen.findByTestId("current-user"));
    await userEvent.click(screen.getByRole("button", { name: en["auth.logout"] }));
    expect(await screen.findByRole("alert")).toHaveTextContent(en["auth.logoutFailed"]);
    expect(screen.getByTestId("current-user")).toHaveTextContent("admin");
    expect(window.location.pathname).toBe("/");
  });

  it("switches to Persian: RTL layout, translated text, remembered", async () => {
    fakeApi({ "GET /auth/me": ANON });
    renderApp("/login");
    await userEvent.click(await screen.findByRole("radio", { name: en["language.fa"] }));
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("fa");
    expect(screen.getByRole("heading", { name: fa["login.title"] })).toBeInTheDocument();
    expect(localStorage.getItem("rpbx.lang")).toBe("fa");
  });

  it("switches theme and remembers it", async () => {
    fakeApi({ "GET /auth/me": ANON });
    renderApp("/login");
    await userEvent.click(await screen.findByRole("radio", { name: en["theme.dark"] }));
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(localStorage.getItem("rpbx.theme")).toBe("dark");
  });

  it("home page shows API health for signed-in users", async () => {
    fakeApi({ "GET /auth/me": { status: 200, body: OPERATOR }, "GET /health": HEALTH });
    renderApp("/");
    await waitFor(() => expect(screen.getByTestId("health")).toHaveTextContent(en["health.ok"]));
  });

  it("shows not found for unknown pages", async () => {
    fakeApi({ "GET /auth/me": ANON });
    renderApp("/nope");
    expect(await screen.findByRole("heading", { name: en["notFound.title"] })).toBeInTheDocument();
  });
});

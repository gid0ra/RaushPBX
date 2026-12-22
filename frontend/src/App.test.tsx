import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "../locales/en.json";
import fa from "../locales/fa.json";
import { App } from "./App";
import i18n, { initI18n } from "./i18n";

function renderApp(fetchImpl: typeof fetch) {
  vi.stubGlobal("fetch", fetchImpl);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

const healthOk = (async () =>
  new Response(JSON.stringify({ status: "ok", version: "0.1.0", checks: {} }), {
    status: 200,
  })) as typeof fetch;

describe("App", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
    document.documentElement.className = "";
  });

  it("shows the home page and API health", async () => {
    renderApp(healthOk);
    expect(screen.getByRole("heading", { name: en["home.title"] })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("health")).toHaveTextContent(en["health.ok"]));
  });

  it("reports an unreachable API", async () => {
    renderApp((async () => {
      throw new TypeError("offline");
    }) as typeof fetch);
    await waitFor(() =>
      expect(screen.getByTestId("health")).toHaveTextContent(en["health.unreachable"]),
    );
  });

  it("switches to Persian: RTL layout, translated text, remembered", async () => {
    renderApp(healthOk);
    await userEvent.selectOptions(screen.getByLabelText(en["language.label"]), "fa");
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("fa");
    expect(screen.getByRole("heading", { name: fa["home.title"] })).toBeInTheDocument();
    expect(localStorage.getItem("rpbx.lang")).toBe("fa");
  });

  it("switches theme and remembers it", async () => {
    renderApp(healthOk);
    await userEvent.click(screen.getByRole("radio", { name: en["theme.dark"] }));
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(localStorage.getItem("rpbx.theme")).toBe("dark");
    await userEvent.click(screen.getByRole("radio", { name: en["theme.light"] }));
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });

  it("shows not found for unknown pages", () => {
    window.history.pushState({}, "", "/nope");
    renderApp(healthOk);
    expect(screen.getByRole("heading", { name: en["notFound.title"] })).toBeInTheDocument();
    window.history.pushState({}, "", "/");
  });
});

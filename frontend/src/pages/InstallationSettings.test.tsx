import { QueryClient } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, ANON, fakeApi } from "../test/fakeApi";

const NAME = "<b>Test</b> شعبه";

function open(path: string, me: object, installation: { name: string; test: boolean }) {
  let stored = installation.name;
  const full = () => ({ status: 200, body: { ...installation, name: stored, host_name: "pbx-host" } });
  fakeApi({
    "GET /auth/me": me as { status: number },
    "GET /setup": { status: 200, body: { needed: false, language: null } },
    "GET /installation": { status: 200, body: installation },
    "GET /settings/installation": full,
    "PUT /settings/installation": (init) => {
      stored = JSON.parse(String(init?.body)).name;
      return full();
    },
  });
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

beforeEach(async () => {
  initI18n();
  await act(() => i18n.changeLanguage("en"));
});

it("shows the band and the name before signing in", async () => {
  open("/login", ANON, { name: NAME, test: true });
  expect(await screen.findByTestId("test-installation")).toHaveTextContent(en["installation.test"]);
  expect(await screen.findByText(NAME)).toBeInTheDocument();
  expect(document.title).toBe(`${NAME} · RaushPBX`);
});

it("has no band and no name on an installation as before, and takes a name", async () => {
  open("/system", { status: 200, body: ADMIN }, { name: "", test: false });
  const field = await screen.findByLabelText(en["installation.name"]);
  expect(screen.queryByTestId("test-installation")).toBeNull();
  expect(document.title).toBe("RaushPBX");
  await userEvent.click(screen.getByRole("button", { name: /admin/ }));
  expect(await screen.findByTestId("installation-name")).toHaveTextContent("pbx-host");
  await userEvent.type(field, "Office");
  await userEvent.click(
    field.closest("form")!.querySelector<HTMLButtonElement>("button[type=submit]")!,
  );
  expect(await screen.findByText(en["installation.saved"])).toBeInTheDocument();
  expect(document.title).toBe("Office · RaushPBX");
});

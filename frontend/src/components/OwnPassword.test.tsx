import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { fakeApi, OPERATOR } from "../test/fakeApi";

const OLD = "the-old-password";
const NEW = "Green-Kettle-47";

function open(answer: () => { status: number; body?: unknown }) {
  const sent: unknown[] = [];
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: OPERATOR },
    "PUT /auth/password": (init?: RequestInit) => {
      sent.push(JSON.parse(String(init?.body)));
      return { body: null, ...answer() };
    },
  });
  window.history.pushState({}, "", "/");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  return { sent, calls };
}

async function dialog() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: `User menu: ${OPERATOR.username}` }));
  await user.click(screen.getByRole("button", { name: en["password.title"] }));
  return { user, box: screen.getByRole("dialog") };
}

async function fill(user: ReturnType<typeof userEvent.setup>, current: string, next: string, again = next) {
  for (const [label, text] of [
    [en["password.current"], current],
    [en["password.new"], next],
    [en["password.again"], again],
  ]) {
    await user.clear(screen.getByLabelText(label));
    await user.type(screen.getByLabelText(label), text);
  }
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: en["password.save"] }));
}

beforeEach(async () => {
  initI18n();
  await act(() => i18n.changeLanguage("en"));
});

describe("Own password", () => {
  it("is changed from the user menu, by an operator too", async () => {
    const { sent, calls } = open(() => ({ status: 204 }));
    const { user } = await dialog();
    expect(screen.getByLabelText(en["password.current"])).toHaveFocus();
    await fill(user, OLD, NEW);
    expect(await screen.findByText(en["password.changed"])).toBeInTheDocument();
    expect(sent).toEqual([{ current: OLD, new: NEW }]);
    // The new session is there, and nobody is sent to the sign-in page.
    expect(calls.filter((c) => c === "GET /auth/me").length).toBeGreaterThan(1);
    expect(window.location.pathname).toBe("/");
  });

  it("checks what is typed before it is sent", async () => {
    const { sent } = open(() => ({ status: 204 }));
    const { user, box } = await dialog();
    await user.click(within(box).getByRole("button", { name: en["password.save"] }));
    expect(screen.getByText(en["password.currentNeeded"])).toBeInTheDocument();
    await fill(user, OLD, "short");
    expect(screen.getByText(en["errors.password.too_short"])).toBeInTheDocument();
    await fill(user, OLD, NEW, `${NEW}x`);
    expect(screen.getByText(en["setup.passwordsDiffer"])).toBeInTheDocument();
    expect(sent).toEqual([]);
  });

  it("shows what is typed only when asked", async () => {
    open(() => ({ status: 204 }));
    const { user } = await dialog();
    const field = screen.getByLabelText(en["password.new"]);
    expect(field).toHaveAttribute("type", "password");
    await user.click(screen.getByLabelText(en["password.show"]));
    expect(field).toHaveAttribute("type", "text");
  });

  it.each(["auth.wrong_password", "auth.too_many_attempts", "password.common", "password.same"] as const)(
    "says why it is refused: %s",
    async (code) => {
      open(() => ({ status: 422, body: { error: { code, message: "" } } }));
      const { user } = await dialog();
      await fill(user, OLD, NEW);
      await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(en[`errors.${code}`]));
    },
  );
});

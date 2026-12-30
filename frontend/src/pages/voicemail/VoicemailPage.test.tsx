import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { trivialPin, validateExtension } from "../../api/extensions";
import { formatDuration } from "../../api/voicemail";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const NOW = "2026-12-23T00:00:00Z";
const ID = "1798063041-00000000";

function backend(me: object) {
  const messages = new Map<string, Record<string, unknown>>([
    [ID, { id: ID, folder: "new", caller_number: "09121234567", caller_name: "Ali", received_at: NOW, duration_seconds: 65 }],
  ]);
  const sent: { key: string; body?: unknown }[] = [];
  const box = () => {
    const all = [...messages.values()];
    return { number: "1001", display_name: "Reception", new: all.filter((m) => m.folder === "new").length,
      old: all.filter((m) => m.folder === "old").length };
  };
  const ext = { number: "1001", display_name: "Reception", enabled: true, call_permission: "national",
    outbound_caller_id: null, voicemail: true, created_at: NOW, updated_at: NOW };
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /voicemail": () => ({ status: 200, body: [box()] }),
    "GET /voicemail/1001/messages": () => ({ status: 200, body: [...messages.values()] }),
    [`POST /voicemail/1001/messages/${ID}/heard`]: () => {
      sent.push({ key: "heard" });
      messages.set(ID, { ...messages.get(ID), folder: "old" });
      return { status: 204 };
    },
    [`DELETE /voicemail/1001/messages/${ID}`]: () => {
      sent.push({ key: "delete" });
      messages.delete(ID);
      return { status: 204 };
    },
    "GET /extensions": { status: 200, body: { items: [ext], total: 1, page: 1, page_size: 25 } },
    "GET /status/extensions": { status: 200, body: { asterisk_state: "up", items: [] } },
    "GET /extensions/1001/voicemail-pin": { status: 200, body: { number: "1001", pin: "5831" } },
    "PATCH /extensions/1001": (init) => {
      const body = JSON.parse(String(init?.body));
      sent.push({ key: "PATCH", body });
      return { status: 200, body: { ...ext, ...body } };
    },
  });
  return { sent, calls };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Voicemail page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("lists mailboxes, marks a message heard and deletes it", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/voicemail");
    const row = await screen.findByTestId("mailbox-1001");
    expect(within(row).getByText("Reception")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: en["voicemail.open"] }));
    const msg = await screen.findByTestId(`message-${ID}`);
    expect(within(msg).getByText("09121234567")).toBeInTheDocument();
    expect(within(msg).getByText("1:05")).toBeInTheDocument();
    expect(msg.querySelector("audio")?.getAttribute("src")).toBe(`/api/voicemail/1001/messages/${ID}/audio`);

    await userEvent.click(within(msg).getByRole("button", { name: en["voicemail.markHeard"] }));
    await waitFor(() => expect(within(screen.getByTestId(`message-${ID}`)).getByText(en["voicemail.folder.old"])).toBeInTheDocument());
    expect(sent).toContainEqual({ key: "heard" });

    await userEvent.click(within(screen.getByTestId(`message-${ID}`)).getByRole("button", { name: en["common.delete"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.delete"] }));
    await screen.findByText(en["voicemail.noMessages"]);
    expect(sent).toContainEqual({ key: "delete" });
  });

  it("shows counts only to an operator", async () => {
    const { calls } = backend(OPERATOR);
    renderAt("/voicemail");
    const row = await screen.findByTestId("mailbox-1001");
    expect(within(row).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText(en["voicemail.adminOnly"])).toBeInTheDocument();
    expect(calls.some((c) => c.includes("/messages"))).toBe(false);
  });

  it("edits voicemail and its PIN on an extension, and shows the PIN", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/extensions");
    await userEvent.click(await screen.findByTestId("ext-1001"));
    const panel = await screen.findByTestId("ext-panel");
    await userEvent.click(within(panel).getByRole("button", { name: en["extensions.pin"] }));
    let dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("5831")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.done"] }));

    await userEvent.click(within(panel).getByRole("button", { name: en["common.edit"] }));
    dialog = await screen.findByRole("dialog");
    const pin = within(dialog).getByLabelText(en["extensions.form.pin"]);
    await userEvent.type(pin, "1234");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["extensions.form.pinTrivial"])).toBeInTheDocument();
    await userEvent.clear(pin);
    await userEvent.type(pin, "5839");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent.find((s) => s.key === "PATCH")?.body).toMatchObject({ voicemail: true, voicemail_pin: "5839" }));
  });
});

describe("voicemail helpers", () => {
  it("formats durations", () => {
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(65)).toBe("1:05");
  });

  it("refuses PINs that are easy to guess, like the API", () => {
    for (const pin of ["1001", "1111", "1234", "9876", "0123"]) expect(trivialPin(pin, "1001")).toBe(true);
    for (const pin of ["5831", "9176", "1357"]) expect(trivialPin(pin, "1001")).toBe(false);
    expect(validateExtension({ current: "1001", display_name: "x", voicemail_pin: "12a4" })).toEqual({
      voicemail_pin: "extensions.form.pinInvalid",
    });
    expect(validateExtension({ number: "1002", display_name: "x", voicemail_pin: "1002" })).toEqual({
      voicemail_pin: "extensions.form.pinTrivial",
    });
  });
});

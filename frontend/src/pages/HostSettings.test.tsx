import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi } from "../test/fakeApi";

const INFO = {
  hostname: "pbx-1",
  os: "Debian GNU/Linux 13 (trixie)",
  kernel: "6.12.0",
  uptime_seconds: 90061,
  disk_total_bytes: 32 * 1024 ** 3,
  disk_free_bytes: 20.5 * 1024 ** 3,
  reboot_required: true,
};

async function openCard(available: boolean, infoReply: { status: number; body: unknown }) {
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: ADMIN },
    "GET /host": { status: 200, body: { available, commands: available ? ["host.info"] : [] } },
    "POST /host/info": infoReply,
  });
  window.history.pushState({}, "", "/system");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  return { calls, card: within(await screen.findByTestId("host")) };
}

describe("Host service card", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("says when the functions are not available", async () => {
    const { card } = await openCard(false, { status: 503, body: {} });
    expect(card.getByText(en["system.host.unavailable"])).toBeInTheDocument();
    expect(card.queryByRole("button")).toBeNull();
  });

  it("shows the server's details only when asked", async () => {
    const { card, calls } = await openCard(true, { status: 200, body: INFO });
    expect(calls).not.toContain("POST /host/info");
    await userEvent.click(card.getByRole("button", { name: en["system.host.show"] }));
    expect(await card.findByText("pbx-1")).toBeInTheDocument();
    expect(card.getByText("20.5 GB free of 32 GB")).toBeInTheDocument();
    expect(card.getByText(en["system.host.rebootNeeded"])).toBeInTheDocument();
  });

  it("explains a failure", async () => {
    const { card } = await openCard(true, { status: 502, body: { error: { code: "host.command_failed" } } });
    await userEvent.click(card.getByRole("button", { name: en["system.host.show"] }));
    expect(await card.findByRole("alert")).toHaveTextContent(en["errors.host.command_failed"]);
  });
});

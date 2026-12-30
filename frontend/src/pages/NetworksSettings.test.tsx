import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi } from "../test/fakeApi";
import { splitSubnets } from "./NetworksSettings";

const LAN = "192.0.2.0/24";
const OTHER = "198.51.100.0/24";

function backend(options: { lockedOut?: boolean; seconds?: number; address?: string } = {}) {
  const state = {
    phone: [LAN],
    management: [LAN],
    pending: null as null | { id: string; management: string[]; seconds_left: number },
    your_address: options.address ?? null,
    pbx_address: "192.0.2.10",
  };
  const bodies: unknown[] = [];
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: ADMIN },
    "GET /status": {
      status: 200,
      body: { asterisk: { state: "up", version: "24.0.0", started_at: null, last_reload_at: null }, extensions: { total: 0, enabled: 0, online: 0 } },
    },
    "GET /settings/networks": () => ({ status: 200, body: state }),
    "PUT /settings/networks": (init) => {
      const body = JSON.parse(String(init?.body));
      bodies.push(body);
      if (options.lockedOut) return { status: 409, body: { error: { code: "network.would_lock_out" } } };
      state.phone = body.phone;
      if (body.management.join() !== state.management.join())
        state.pending = { id: "abc", management: body.management, seconds_left: options.seconds ?? 60 };
      return { status: 200, body: { ...state } };
    },
    "POST /settings/networks/confirm": (init) => {
      bodies.push(JSON.parse(String(init?.body)));
      state.management = state.pending!.management;
      state.pending = null;
      return { status: 200, body: { ...state } };
    },
    "POST /settings/networks/revert": () => {
      state.pending = null;
      return { status: 200, body: { ...state } };
    },
  });
  return { calls, bodies };
}

async function openForm() {
  window.history.pushState({}, "", "/system/network");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  const phone = await screen.findByLabelText(en["system.networks.phone"]);
  const management = screen.getByLabelText(en["system.networks.management"]);
  // The other forms on the page have a Save button too.
  const form = phone.closest("form")!;
  const save = Array.from(form.querySelectorAll("button")).find((b) => b.type === "submit")!;
  return { phone, management, save };
}

describe("Phone and management networks", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("splits what was typed", () => {
    expect(splitSubnets(` ${LAN}\n${OTHER}, 10.0.0.0/8،10.1.0.1 \n`)).toEqual([LAN, OTHER, "10.0.0.0/8", "10.1.0.1"]);
    expect(splitSubnets(" \n")).toEqual([]);
  });

  it("saves phone networks at once", async () => {
    const api = backend();
    const { phone, save } = await openForm();
    await userEvent.type(phone, `\n${OTHER}`);
    await userEvent.click(save);
    expect(await screen.findByText(en["system.networks.saved"])).toBeInTheDocument();
    expect(api.bodies).toEqual([{ phone: [LAN, OTHER], management: [LAN] }]);
    expect(screen.queryByText(en["system.networks.pendingTitle"])).not.toBeInTheDocument();
  });

  it("asks to keep a management change", async () => {
    const api = backend();
    const { management, save } = await openForm();
    await userEvent.type(management, `\n${OTHER}`);
    await userEvent.click(save);
    expect(await screen.findByText(en["system.networks.pendingTitle"])).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en["system.networks.keep"] }));
    expect(await screen.findByText(en["system.networks.kept"])).toBeInTheDocument();
    expect(api.bodies[1]).toEqual({ id: "abc" });
    expect(screen.queryByText(en["system.networks.pendingTitle"])).not.toBeInTheDocument();
  });

  it("goes back on request, and says so when the time is over", async () => {
    backend({ seconds: 1 });
    const { management, save } = await openForm();
    await userEvent.type(management, `\n${OTHER}`);
    await userEvent.click(save);
    expect(await screen.findByText(en["system.networks.pendingOver"], {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en["system.networks.keep"] })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en["system.networks.showOld"] }));
    await waitFor(() => expect(management).toHaveValue(LAN));
    expect(screen.getByText(en["system.networks.reverted"])).toBeInTheDocument();
  });

  it("refuses an empty list and shows the lock-out message", async () => {
    const api = backend({ lockedOut: true, address: "192.0.2.20" });
    const { management, save } = await openForm();
    expect(screen.getByText(/192\.0\.2\.20/)).toBeInTheDocument();
    await userEvent.clear(management);
    await userEvent.click(save);
    expect(screen.getByText(en["errors.network.empty"])).toBeInTheDocument();
    expect(api.bodies).toEqual([]);
    await userEvent.type(management, OTHER);
    await userEvent.click(save);
    expect(await screen.findByText(en["errors.network.would_lock_out"])).toBeInTheDocument();
  });
});

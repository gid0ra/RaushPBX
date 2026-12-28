import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../locales/en.json";
import type { Backups } from "../api/backups";
import { App } from "../App";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi } from "../test/fakeApi";

const NAME = "raushpbx-20270101-030000.tar.gz.age";
const EMPTY: Backups = {
  available: true,
  running: false,
  passphrase_set: false,
  enabled: false,
  time: "03:00",
  weekday: null,
  timezone: "Asia/Tehran",
  keep: 7,
  last_at: null,
  last_error: null,
  last_good: null,
  free: 5e9,
  files: [],
};
const FILE = { name: NAME, size: 2_500_000, created: "2027-01-01T03:00:00Z" };

function open(state: Partial<Backups>) {
  let current: Backups = { ...EMPTY, ...state };
  const bodies: unknown[] = [];
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: ADMIN },
    "GET /backups": () => {
      const body = current;
      if (current.running) current = { ...current, running: false, files: [FILE] };
      return { status: 200, body };
    },
    "PUT /backups/settings": (init) => {
      const { passphrase, ...rest } = JSON.parse(String(init?.body));
      bodies.push({ passphrase, ...rest });
      current = { ...current, ...rest, passphrase_set: current.passphrase_set || !!passphrase };
      return { status: 200, body: current };
    },
    "POST /backups": () => {
      current = { ...current, running: true };
      return { status: 202, body: current };
    },
    [`DELETE /backups/${NAME}`]: () => {
      current = { ...current, files: [] };
      return { status: 204 };
    },
  });
  window.history.pushState({}, "", "/system");
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
  return { calls, bodies };
}

const card = async () => within(await screen.findByTestId("backups"));

describe("Backups", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("asks for a good pass phrase before the first backup", async () => {
    const user = userEvent.setup();
    const { bodies } = open({});
    const c = await card();
    expect(c.getByRole("button", { name: en["system.backup.create"] })).toBeDisabled();
    const pass = c.getByLabelText(en["system.backup.passphrase"]);
    const again = c.getByLabelText(en["system.backup.passphraseAgain"]);
    const save = c.getByRole("button", { name: en["system.backup.save"] });

    await user.type(pass, "short");
    await user.click(save);
    expect(c.getByText(en["errors.backup.passphrase_too_short"])).toBeInTheDocument();
    await user.type(pass, " but longer now");
    await user.click(save);
    expect(c.getByText(en["system.backup.passphraseDifferent"])).toBeInTheDocument();
    expect(bodies).toEqual([]);

    await user.type(again, "short but longer now");
    await user.click(c.getByLabelText(en["system.backup.enabled"]));
    await user.selectOptions(c.getByLabelText(en["system.backup.day"]), "4");
    await user.click(save);
    expect(await c.findByText(en["system.backup.saved"])).toBeInTheDocument();
    expect(bodies).toEqual([
      { passphrase: "short but longer now", enabled: true, time: "03:00", weekday: 4 },
    ]);
    expect(pass).toHaveValue("");
    expect(c.getByRole("button", { name: en["system.backup.create"] })).toBeEnabled();
  });

  it("makes, offers and deletes a backup", async () => {
    const user = userEvent.setup();
    const { calls } = open({ passphrase_set: true });
    const c = await card();
    await user.click(c.getByRole("button", { name: en["system.backup.create"] }));
    expect(await c.findByRole("button", { name: en["system.backup.running"] })).toBeDisabled();
    const link = await c.findByRole("link", { name: en["system.backup.download"] }, { timeout: 6000 });
    expect(link).toHaveAttribute("href", `/api/backups/${NAME}`);
    expect(c.getByText("2.5 MB")).toBeInTheDocument();

    await user.click(c.getByRole("button", { name: en["common.delete"] }));
    const dialog = within(screen.getByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: en["common.delete"] }));
    await waitFor(() => expect(calls).toContain(`DELETE /backups/${NAME}`));
    await waitFor(() => expect(c.queryByText("2.5 MB")).not.toBeInTheDocument());
  }, 15_000);

  it("says why the last backup failed", async () => {
    open({ last_at: "2027-01-01T03:00:00Z", last_error: "backup.no_space", passphrase_set: true });
    expect(await (await card()).findByText(en["errors.backup.no_space"])).toBeInTheDocument();
  });

  it("explains a missing directory", async () => {
    open({ available: false });
    expect(await (await card()).findByText(en["errors.backup.no_directory"])).toBeInTheDocument();
  });
});

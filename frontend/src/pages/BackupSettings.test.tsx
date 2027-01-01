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
  recordings: false,
  recordings_bytes: 3 * 1024 ** 3,
  timezone: "Asia/Tehran",
  keep: 7,
  last_at: null,
  last_error: null,
  last_good: null,
  free: 5e9,
  files: [],
  problems: [],
  target: null,
  restoring: false,
  restore_at: null,
  restore_error: null,
  copy_at: null,
  copy_error: null,
  copy_good: null,
};
const FILE = { name: NAME, size: 2_500_000, created: "2027-01-01T03:00:00Z" };

function open(state: Partial<Backups>, path = "/system/backups", key = "SHA256:first") {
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
    "POST /backups/target/host-key": () => ({
      status: 200,
      body: { host_key: `ssh-ed25519 ${key}`, fingerprint: key },
    }),
    "POST /backups/upload": (_init, url) => {
      bodies.push(url.searchParams.get("name"));
      current = { ...current, files: [FILE] };
      return { status: 200, body: current };
    },
    [`POST /backups/${NAME}/restore`]: (init) => {
      const body = JSON.parse(String(init?.body));
      if (body.passphrase !== "right") return { status: 422, body: { error: { code: "backup.wrong_passphrase" } } };
      current = { ...current, running: true, restoring: true };
      return { status: 202, body: current };
    },
    "PUT /backups/target": (init) => {
      const body = JSON.parse(String(init?.body));
      bodies.push(body);
      if (body.password === "wrong") return { status: 422, body: { error: { code: "backup.target_login" } } };
      const { kind, host, port, share, folder, username } = body;
      current = {
        ...current,
        target: { kind, host, port, share, folder, username, fingerprint: body.host_key ? key : null },
      };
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
  window.history.pushState({}, "", path);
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
    expect(c.getByText(/about 3 GB larger/)).toBeInTheDocument();
    await user.click(c.getByLabelText(en["system.backup.recordings"]));
    await user.click(save);
    expect(await c.findByText(en["system.backup.saved"])).toBeInTheDocument();
    expect(bodies).toEqual([
      { passphrase: "short but longer now", enabled: true, time: "03:00", weekday: 4, recordings: true },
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

  it("brings in a file and restores it only with the right pass phrase", async () => {
    const user = userEvent.setup();
    const { bodies } = open({});
    const c = await card();
    await user.upload(c.getByLabelText(en["system.backup.restore.upload"]), new File(["x"], NAME));
    await user.click(await c.findByRole("button", { name: en["system.backup.restore.button"] }));
    expect(bodies).toEqual([NAME]);
    const dialog = within(screen.getByRole("dialog"));
    const confirm = dialog.getByRole("button", { name: en["system.backup.restore.confirm"] });
    expect(confirm).toBeDisabled();
    const pass = dialog.getByLabelText(en["system.backup.restore.passphrase"]);
    await user.type(pass, "wrong");
    await user.click(confirm);
    expect(await dialog.findByText(en["errors.backup.wrong_passphrase"])).toBeInTheDocument();
    await user.clear(pass);
    await user.type(pass, "right");
    await user.click(confirm);
    expect(await c.findByText(en["system.backup.restore.running"])).toBeInTheDocument();
  });

  it("says why the last backup failed", async () => {
    open({ last_at: "2027-01-01T03:00:00Z", last_error: "backup.no_space", passphrase_set: true });
    expect(await (await card()).findByText(en["errors.backup.no_space"])).toBeInTheDocument();
  });

  it("explains a missing directory", async () => {
    open({ available: false });
    expect(await (await card()).findByText(en["errors.backup.no_directory"])).toBeInTheDocument();
  });

  const target = async () => within(await screen.findByTestId("backup-target"));
  const SAVED = {
    kind: "sftp",
    host: "nas",
    port: null,
    share: "",
    folder: "/b",
    username: "pbx",
    fingerprint: "SHA256:old",
  } as const;

  it("saves an SFTP target only with a confirmed key", async () => {
    const user = userEvent.setup();
    const { bodies } = open({});
    const c = await target();
    await user.type(c.getByLabelText(en["system.backup.target.host"]), "nas");
    await user.type(c.getByLabelText(en["system.backup.target.username"]), "pbx");
    await user.type(c.getByLabelText(en["system.backup.target.password"]), "pw");
    await user.click(c.getByRole("button", { name: en["system.backup.target.save"] }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("SHA256:first")).toBeInTheDocument();
    expect(bodies).toEqual([]);
    await user.click(dialog.getByRole("button", { name: en["system.backup.target.keyAccept"] }));
    expect(await screen.findByRole("button", { name: en["system.backup.target.remove"] })).toBeInTheDocument();
    expect(bodies).toEqual([
      {
        kind: "sftp",
        host: "nas",
        port: null,
        share: "",
        folder: "",
        username: "pbx",
        password: "pw",
        host_key: "ssh-ed25519 SHA256:first",
      },
    ]);
  });

  it("warns about a changed key", async () => {
    const user = userEvent.setup();
    open({ target: SAVED });
    await user.click((await target()).getByRole("button", { name: en["system.backup.target.save"] }));
    expect(await screen.findByText(en["system.backup.target.keyChanged"])).toBeInTheDocument();
  });

  it("saves an SMB target and shows why it was refused", async () => {
    const user = userEvent.setup();
    open({});
    const c = await target();
    await user.selectOptions(c.getByLabelText(en["system.backup.target.kind"]), "smb");
    await user.type(c.getByLabelText(en["system.backup.target.host"]), "nas");
    await user.type(c.getByLabelText(en["system.backup.target.share"]), "backups");
    await user.type(c.getByLabelText(en["system.backup.target.username"]), "pbx");
    await user.type(c.getByLabelText(en["system.backup.target.password"]), "wrong");
    await user.click(c.getByRole("button", { name: en["system.backup.target.save"] }));
    expect(await c.findByText(en["errors.backup.target_login"])).toBeInTheDocument();
  });

  it("warns on the dashboard until it is solved", async () => {
    open({ problems: ["copy_failed"] }, "/");
    expect(await screen.findByText(en["dashboard.backupOpen"])).toHaveAttribute("href", "/system/backups");
  });
});

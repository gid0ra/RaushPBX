import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { formatDuration, validateMenu, validateSchedule } from "../../api/ivr";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const NOW = "2026-12-23T00:00:00Z";
const E = (number: string, display_name: string) => ({ number, display_name, enabled: true, call_permission: "national", outbound_caller_id: null, created_at: NOW, updated_at: NOW });
const S = (id: number, label: string, duration_ms: number | null) => ({ id, label, duration_ms, source: duration_ms ? "upload" : null, version: 1, asterisk_name: `rpbx/sound-${id}`, updated_at: NOW });

function backend(me: object) {
  const sounds = new Map<number, Record<string, unknown>>([[1, S(1, "Welcome", 4200)]]);
  const menus = new Map<string, Record<string, unknown>>();
  const schedules = new Map<number, Record<string, unknown>>();
  const sent: { key: string; body: unknown }[] = [];
  let recording: Record<string, unknown> | null = null;
  const json = (init?: RequestInit) => JSON.parse(String(init?.body));
  fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /extensions": { status: 200, body: { items: [E("1001", "Reception"), E("1002", "Sales")], total: 2, page: 1, page_size: 200 } },
    "GET /settings/calls": { status: 200, body: { max_outbound_calls: null, inbound_default: { type: "hangup" }, timezone: "Asia/Tehran" } },
    "GET /sounds": () => ({ status: 200, body: [...sounds.values()] }),
    "POST /sounds": (init) => {
      const s = S(2, json(init).label, null);
      sounds.set(2, s);
      sent.push({ key: "POST /sounds", body: json(init) });
      return { status: 201, body: s };
    },
    "PUT /sounds/2/audio": (init) => {
      sent.push({ key: "PUT /sounds/2/audio", body: (init?.body as FormData).get("file") });
      sounds.set(2, S(2, String(sounds.get(2)?.label), 3000));
      return { status: 200, body: sounds.get(2) };
    },
    "DELETE /sounds/1": { status: 409, body: { error: { code: "sound.in_use", message: "" } } },
    "GET /sounds/recording": () => ({ status: 200, body: recording }),
    "PUT /sounds/1/recording": (init) => {
      recording = { sound_id: 1, extension: json(init).extension, until: "2026-12-23T10:30:00Z" };
      return { status: 200, body: recording };
    },
    "DELETE /sounds/recording": () => {
      recording = null;
      return { status: 204 };
    },
    "GET /menus": () => ({ status: 200, body: [...menus.values()] }),
    "POST /menus": (init) => {
      const body = json(init);
      sent.push({ key: "POST /menus", body });
      menus.set(body.number, body);
      return { status: 201, body };
    },
    "GET /schedules": () => ({ status: 200, body: [...schedules.values()] }),
    "POST /schedules": (init) => {
      const body = json(init);
      sent.push({ key: "POST /schedules", body });
      schedules.set(5, { ...body, id: 5, open_now: true, timezone: "Asia/Tehran" });
      return { status: 201, body: schedules.get(5) };
    },
  });
  return { sent, menus };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Sounds page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("operator can listen but not change", async () => {
    backend(OPERATOR);
    renderAt("/sounds");
    const row = await screen.findByTestId("sound-1");
    expect(row).toHaveTextContent("0:04");
    expect(within(row).getByLabelText("Play Welcome")).toHaveAttribute("src", "/api/sounds/1/audio?v=1");
    expect(screen.queryByRole("button", { name: en["sounds.create"] })).not.toBeInTheDocument();
  });

  it("adds a sound with a file, arms recording and shows a refused delete", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/sounds");
    await screen.findByTestId("sound-1");
    await userEvent.click(screen.getByRole("button", { name: en["sounds.create"] }));
    let dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(en["sounds.field.label"]), "Closed");
    const file = new File(["RIFF"], "closed.wav", { type: "audio/wav" });
    await userEvent.upload(within(dialog).getByLabelText(en["sounds.field.file"]), file);
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent.map((s) => s.key)).toEqual(["POST /sounds", "PUT /sounds/2/audio"]);
    expect((sent[1].body as File).name).toBe("closed.wav");
    expect(await screen.findByTestId("sound-2")).toHaveTextContent("0:03");

    const row = screen.getByTestId("sound-1");
    await userEvent.click(within(row).getByRole("button", { name: en["sounds.record"] }));
    dialog = await screen.findByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["sounds.field.extension"]), "1002");
    await userEvent.click(within(dialog).getByRole("button", { name: en["sounds.startRecording"] }));
    const banner = await screen.findByText(/Extension 1002 can record "Welcome"/);
    expect(banner).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en["sounds.stopRecording"] }));
    await waitFor(() => expect(screen.queryByText(/can record/)).not.toBeInTheDocument());

    await userEvent.click(within(row).getByRole("button", { name: en["common.delete"] }));
    dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.delete"] }));
    expect(await within(dialog).findByText(en["errors.sound.in_use"])).toBeInTheDocument();
  });
});

describe("Voice menus page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("builds a menu from a sound with keys and a fallback", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/menus");
    await screen.findByText(en["menus.empty"]);
    await userEvent.click(screen.getByRole("button", { name: en["menus.create"] }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(en["menus.field.number"])).toHaveValue("2000");
    await userEvent.type(within(dialog).getByLabelText(en["menus.field.name"]), "Main menu");
    await waitFor(() => expect(within(dialog).getAllByRole("option", { name: "Welcome" })).toHaveLength(2));
    await userEvent.selectOptions(within(dialog).getByLabelText(en["menus.field.greeting"]), "1");
    // Key 1 -> extension 1002; key 2 -> this menu again; key 9 -> repeat.
    await userEvent.click(within(dialog).getByRole("button", { name: en["menus.form.addKey"] }));
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Key 1 goes to: which extension" }), "1002");
    await userEvent.click(within(dialog).getByRole("button", { name: en["menus.form.addKey"] }));
    await userEvent.selectOptions(within(dialog).getByLabelText("Key 2 goes to"), "menu");
    await userEvent.click(within(dialog).getByRole("button", { name: en["menus.form.addKey"] }));
    await userEvent.selectOptions(within(dialog).getAllByLabelText(en["menus.field.key"])[2], "9");
    await userEvent.selectOptions(within(dialog).getByLabelText("Key 9 goes to"), "repeat");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["menus.field.fallback"]), "extension");
    await userEvent.clear(within(dialog).getByLabelText(en["menus.field.tries"]));
    await userEvent.type(within(dialog).getByLabelText(en["menus.field.tries"]), "9");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["menus.form.triesInvalid"])).toBeInTheDocument();
    await userEvent.clear(within(dialog).getByLabelText(en["menus.field.tries"]));
    await userEvent.type(within(dialog).getByLabelText(en["menus.field.tries"]), "2");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent[0]).toEqual({
      key: "POST /menus",
      body: {
        number: "2000",
        name: "Main menu",
        greeting_sound_id: 1,
        invalid_sound_id: null,
        timeout: 5,
        tries: 2,
        direct_dial: false,
        options: [
          { key: "1", type: "extension", target: "1002" },
          { key: "2", type: "menu", target: "2000" },
          { key: "9", type: "repeat" },
        ],
        fallback: { type: "extension", target: "1001" },
      },
    });
    const row = await screen.findByTestId("menu-2000");
    expect(row).toHaveTextContent("Welcome");
    expect(row).toHaveTextContent("Extension 1002 · Sales");
    expect(row).toHaveTextContent("Repeat the menu");
  });
});

describe("Office hours page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("creates office hours with the Iranian week and a holiday", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/hours");
    await screen.findByText(en["hours.empty"]);
    expect(screen.getByLabelText(en["hours.timezone"])).toHaveValue("Asia/Tehran");
    await userEvent.click(screen.getByRole("button", { name: en["hours.create"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(en["hours.field.name"]), "Office");
    // Thursday 08:00-12:00 becomes 08:00-13:00.
    const end = within(dialog).getByLabelText(en["hours.field.end"], { selector: "#range-end-1" });
    await userEvent.clear(end);
    await userEvent.type(end, "13:00");
    await userEvent.click(within(dialog).getByRole("button", { name: en["hours.form.addHoliday"] }));
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["hours.form.dateInvalid"])).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(en["hours.field.date"]), "2027-03-21");
    await userEvent.type(within(dialog).getByLabelText(en["hours.field.holidayLabel"]), "Nowruz");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent[0]).toEqual({
      key: "POST /schedules",
      body: {
        name: "Office",
        ranges: [
          { days: ["sat", "sun", "mon", "tue", "wed"], start: "08:00", end: "16:00" },
          { days: ["thu"], start: "08:00", end: "13:00" },
        ],
        holidays: [{ date: "2027-03-21", label: "Nowruz" }],
      },
    });
    const row = await screen.findByTestId("schedule-5");
    expect(row).toHaveTextContent("Sat, Sun, Mon, Tue, Wed 08:00–16:00");
    expect(row).toHaveTextContent("1 holiday");
    expect(row).toHaveTextContent(en["hours.open"]);
  });
});

describe("validation helpers", () => {
  it("checks menus", () => {
    const ok = { number: "2000", name: "Main", timeout: "5", tries: "3", options: [], fallback: { type: "hangup" as const } };
    expect(validateMenu(ok)).toEqual({});
    expect(
      validateMenu({
        ...ok,
        number: "2100",
        options: [
          { key: "1", type: "hangup" },
          { key: "1", type: "repeat" },
          { key: "2", type: "extension", target: "" },
        ],
      }),
    ).toEqual({ number: "menus.form.numberInvalid", "option-1": "menus.form.keyTwice", "option-2": "destination.needed" });
  });

  it("checks office hours", () => {
    expect(validateSchedule({ name: "x", ranges: [{ days: ["sat"], start: "08:00", end: "24:00" }], holidays: [] })).toEqual({});
    expect(
      validateSchedule({
        name: "x",
        ranges: [
          { days: [], start: "08:00", end: "16:00" },
          { days: ["sat"], start: "16:00", end: "08:00" },
        ],
        holidays: [
          { date: "2027-03-21", label: "" },
          { date: "2027-03-21", label: "" },
        ],
      }),
    ).toEqual({ "range-0": "hours.form.daysNeeded", "range-1": "hours.form.timeInvalid", "holiday-1": "hours.form.dateTwice" });
  });

  it("formats a length", () => {
    expect(formatDuration(65_400)).toBe("1:05");
    expect(formatDuration(null)).toBe("");
  });
});

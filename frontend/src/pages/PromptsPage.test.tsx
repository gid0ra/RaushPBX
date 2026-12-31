import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import en from "../../locales/en.json";
import type { Prompt } from "../api/promptFiles";
import i18n, { initI18n } from "../i18n";
import { fakeApi } from "../test/fakeApi";
import { PromptsPage } from "./PromptsPage";

const VOICES = [{ id: "xx-a", language: "fa", names: { en: "Voice A" }, gender: null, preselected: true }];
const prompt = (no: number, name: string, text: string, more: Partial<Prompt> = {}): Prompt => ({
  no, name, text, area: "calls", tone: "calm", piece: false, state: "default", can_go_back: false, has_audio: true, ...more,
});
const PROMPTS = [
  prompt(1, "one", "First words"),
  prompt(2, "two", "Second words", { state: "missing", has_audio: false }),
  prompt(3, "digits/3", "Third words", { area: "numbers", piece: true, state: "waiting", can_go_back: true }),
];
const report = (problems: string[] = []) => ({ duration_ms: 1000, level_db: -20, problems });
const LIST = "GET /prompts/files/xx-a";

beforeEach(async () => {
  initI18n();
  await act(() => i18n.changeLanguage("en"));
});

function open(more: Parameters<typeof fakeApi>[0] = {}) {
  const calls = fakeApi({
    "GET /prompts": { status: 200, body: { voice: "xx-a", voices: VOICES, suggest: false } },
    [LIST]: {
      status: 200,
      body: { voice: "xx-a", language: "fa", percent: 66, pieces: 5, pieces_missing: 4, prompts: PROMPTS },
    },
    ...more,
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PromptsPage />
    </QueryClientProvider>,
  );
  return calls;
}

it("lists the prompts, filters them and plays one at a time", async () => {
  open();
  const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockReturnValue();
  expect(await screen.findByText("First words")).toBeInTheDocument();
  expect(screen.getByText(/Still missing: 4/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Listen: Second words" })).toBeNull();

  await userEvent.click(screen.getByRole("button", { name: "Listen: First words" }));
  await userEvent.click(screen.getByRole("button", { name: "Listen: Third words" }));
  expect(play).toHaveBeenCalledTimes(2);
  expect(screen.getAllByRole("button", { name: /^Stop:/ })).toHaveLength(1);
  expect(document.querySelector("audio")).toHaveAttribute("src", "/api/prompts/files/xx-a/3/audio/current");

  await userEvent.selectOptions(screen.getByLabelText(en["promptList.show"]), "missing");
  expect(screen.getByRole("option", { name: "Not recorded yet (1)" })).toBeInTheDocument();
  expect(screen.queryByText("First words")).toBeNull();
  expect(screen.getByText("Second words")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(en["promptList.search"]), "nothing");
  expect(screen.getByText(en["promptList.empty"])).toBeInTheDocument();
});

it("replaces a prompt only after a choice between the two versions", async () => {
  const used: unknown[] = [];
  const calls = open({
    "POST /prompts/files/xx-a/1/upload": {
      status: 201,
      body: { token: "abc", before: report(["quiet"]), after: report() },
    },
    "POST /prompts/pending/abc/use": (init) => {
      used.push(JSON.parse(String(init?.body)));
      return { status: 204 };
    },
    "DELETE /prompts/pending/abc": { status: 204 },
  });
  const file = new File(["x"], "a.wav", { type: "audio/wav" });
  const start = async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Replace: First words" }));
    const dialog = within(screen.getByRole("dialog"));
    await userEvent.upload(dialog.getByLabelText(en["sounds.field.file"]), file);
    await userEvent.click(dialog.getByRole("button", { name: en["promptList.check"] }));
    expect(await dialog.findByText(en["promptList.problems.quiet"])).toBeInTheDocument();
    return dialog;
  };

  let dialog = await start();
  expect(dialog.getByRole("radio", { name: /Prepared for the phone/ })).toBeChecked();
  await userEvent.click(dialog.getByRole("button", { name: en["common.cancel"] }));
  expect(calls).toContain("DELETE /prompts/pending/abc");
  expect(used).toEqual([]);

  dialog = await start();
  await userEvent.click(dialog.getByRole("radio", { name: /As uploaded/ }));
  await userEvent.click(dialog.getByRole("button", { name: en["promptList.use"] }));
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(used).toEqual([{ prepared: false }]);
});

it("adds a voice, checks a ZIP file and uses it only when told to", async () => {
  const own = { id: "own-1", language: "fa", names: { en: "Office" }, gender: null, preselected: false, own: true };
  const list = { voice: "own-1", language: "fa", percent: 0, pieces: 5, pieces_missing: 5, prompts: [PROMPTS[1]] };
  const zip = {
    voice: "own-1", working: false, done: 2, total: 2, error: null, missing: 7, doubled: [], twice: ["three"],
    unknown: ["x/other.wav"], unknown_count: 1, ignored: 4,
    prompts: [
      { no: 1, name: "one", text: "First words", replaces: true, problems: ["quiet"], error: null },
      { no: 2, name: "two", text: "Second words", replaces: false, problems: [], error: "sound.invalid_file" },
    ],
  };
  let voices: unknown[] = VOICES;
  let checks = 0;
  const calls = open({
    "GET /prompts": () => ({ status: 200, body: { voice: "xx-a", voices, suggest: false } }),
    "POST /prompts/voices": () => {
      voices = [...VOICES, own];
      return { status: 201, body: { id: "own-1" } };
    },
    "GET /prompts/files/own-1": { status: 200, body: list },
    "POST /prompts/voices/own-1/zip": { status: 202, body: { token: "abc" } },
    "GET /prompts/zips/abc": () => ({ status: 200, body: checks++ ? zip : { ...zip, working: true, done: 1 } }),
    "POST /prompts/zips/abc/use": { status: 204 },
  });
  await screen.findByText("First words");
  expect(screen.queryByRole("button", { name: en["voiceZip.title"] })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: en["ownVoice.add"] }));
  await userEvent.click(screen.getByRole("button", { name: en["ownVoice.create"] }));
  expect(screen.getByText(en["ownVoice.nameNeeded"])).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(en["ownVoice.name"]), "Office");
  await userEvent.click(screen.getByRole("button", { name: en["ownVoice.create"] }));

  await userEvent.click(await screen.findByRole("button", { name: en["voiceZip.title"] }));
  const dialog = within(screen.getByRole("dialog"));
  await userEvent.upload(dialog.getByLabelText(en["voiceZip.file"]), new File(["x"], "a.zip", { type: "application/zip" }));
  await userEvent.click(dialog.getByRole("button", { name: en["voiceZip.check"] }));
  expect(await dialog.findByText("Checking the sounds: 1 of 2")).toBeInTheDocument();
  expect(await dialog.findByText(en["promptList.problems.quiet"], {}, { timeout: 3000 })).toBeInTheDocument();
  expect(dialog.getByText(en["errors.sound.invalid_file"])).toBeInTheDocument();
  expect(dialog.getByText("x/other.wav")).toBeInTheDocument();
  expect(calls).not.toContain("POST /prompts/zips/abc/use");
  await userEvent.click(dialog.getByRole("button", { name: "Use these sounds (1)" }));
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(calls).toContain("POST /prompts/zips/abc/use");
});

it("records on a phone and shows the sound when it has arrived", async () => {
  let arrived = false;
  const calls = open({
    "GET /extensions": { status: 200, body: { items: [{ number: "1001", display_name: "Desk", enabled: true }], total: 1 } },
    "POST /prompts/files/xx-a/1/recording": {
      status: 201,
      body: { token: "abc", extension: "1001", until: "2030-01-01T10:00:00Z" },
    },
    "GET /prompts/pending/abc": () => ({
      status: 200,
      body: arrived ? { token: "abc", before: report(), after: report() } : null,
    }),
    "DELETE /prompts/pending/abc": { status: 204 },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Replace: First words" }));
  const dialog = within(screen.getByRole("dialog"));
  await userEvent.click(dialog.getByRole("radio", { name: en["promptList.source.phone"] }));
  await dialog.findByRole("option", { name: "1001 · Desk" });
  await userEvent.click(dialog.getByRole("button", { name: en["promptList.phone.start"] }));
  expect(await dialog.findByText(/Waiting for extension 1001/)).toBeInTheDocument();
  arrived = true;
  expect(await dialog.findByRole("button", { name: en["promptList.use"] }, { timeout: 4000 })).toBeEnabled();
  await userEvent.click(dialog.getByRole("button", { name: en["common.cancel"] }));
  expect(calls).toContain("DELETE /prompts/pending/abc");
});

it("says why the microphone cannot be used", async () => {
  open();
  await userEvent.click(await screen.findByRole("button", { name: "Replace: First words" }));
  await userEvent.click(screen.getByRole("radio", { name: en["promptList.source.microphone"] }));
  expect(screen.getByText(en["promptList.mic.insecure"])).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: en["promptList.mic.start"] })).toBeNull();
});

it("goes back to the version before", async () => {
  const calls = open({ "POST /prompts/files/xx-a/3/previous": { status: 204 } });
  await userEvent.click(await screen.findByRole("button", { name: en["promptList.previous"] }));
  await vi.waitFor(() => expect(calls.filter((c) => c === LIST)).toHaveLength(2));
  expect(calls).toContain("POST /prompts/files/xx-a/3/previous");
});

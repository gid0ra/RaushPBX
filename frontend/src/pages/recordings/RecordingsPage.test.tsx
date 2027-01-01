import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import type { Recording } from "../../api/recordings";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";
import { gaps, voices } from "./Player";

const RECORDING: Recording = {
  id: 5,
  started_at: "2026-12-22T10:00:05Z",
  duration_ms: 65_000,
  state: "ready",
  parts: [
    { at: 0, ms: 20_000, who: ["1001", "trunk-main"], never: null },
    { at: 20_000, ms: null, who: [], never: "1009" },
    { at: 30_000, ms: 35_000, who: ["1002", "trunk-main"], never: null },
  ],
  sides: ["1001", "trunk-main", "1002"],
  bytes: 1000,
};
const call = (id: number, recording: Recording | null) => ({
  id, start: "2026-12-22T10:00:00Z", answer: null, end: null, duration: 70, talk: 65, direction: "inbound",
  from_number: "09120000000", to_number: "02100000000", extension: "1001", trunk: "main", result: "answered",
  records: 1, menus: [], recording,
});

function backend(user: object, state = {}) {
  const sent: { key: string; body?: unknown }[] = [];
  let found = [
    call(7, RECORDING),
    call(8, { ...RECORDING, id: 6, state: "silent", sides: [], parts: [{ at: 0, ms: null, who: [], never: "1009" }] }),
  ];
  let settings = {
    all: false, keep_days: 90, max_gb: 20, level: "ok", used_bytes: 0, free_bytes: 1e11, waiting: 0, ...state,
  };
  const calls = fakeApi({
    "GET /auth/me": { status: 200, body: user },
    "GET /queues": { status: 200, body: [] },
    "GET /ring-groups": { status: 200, body: [] },
    "GET /trunks": { status: 200, body: [] },
    "GET /menus": { status: 200, body: [] },
    "GET /cdr": () => ({ status: 200, body: { items: found, total: found.length, page: 1, page_size: 50 } }),
    "GET /recordings/settings": () => ({ status: 200, body: settings }),
    "PUT /recordings/settings": (init) => {
      const body = JSON.parse(String(init?.body));
      sent.push({ key: "PUT", body });
      settings = { ...settings, ...body };
      return { status: 200, body: settings };
    },
    "GET /recordings/5": { status: 200, body: { ...RECORDING, peaks: [[10, 0], [0, 20], [0, 30]] } },
    "DELETE /recordings/5": () => {
      sent.push({ key: "DELETE" });
      found = [];
      return { status: 204 };
    },
  });
  return { calls, sent };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Recordings", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("puts the files of one person together, and knows where nothing was recorded", () => {
    expect(voices(["a", "b", "a"], [[1, 0], [5, 5], [0, 3]])).toEqual([
      { who: "a", bars: [1, 3] },
      { who: "b", bars: [5, 5] },
    ]);
    expect(gaps(RECORDING)).toEqual([{ at: 20_000, end: 30_000, who: "1009" }]);
  });

  it("plays, offers both downloads and deletes after a question", async () => {
    const { calls, sent } = backend(ADMIN);
    renderAt("/recordings");
    const row = await screen.findByTestId("recorded-7");
    expect(calls.some((c) => c.startsWith("GET /cdr?") && c.includes("recorded=true"))).toBe(true);
    // Why there is nothing to play is said in the list.
    expect(within(screen.getByTestId("recorded-8")).getByText("Recording is off for 1009")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button"));
    const player = await screen.findByTestId("player");
    expect(player.querySelector("audio")).toHaveAttribute("src", "/api/recordings/5/audio");
    expect(await within(player).findByText("Extension 1001")).toBeInTheDocument();
    expect(within(player).getByText("Outside: 09120000000")).toBeInTheDocument();
    expect(within(player).getByText("Recording is off for 1009")).toBeInTheDocument();
    expect(within(player).getByText("0:00 of 1:05")).toBeInTheDocument();
    const links = within(player).getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(links).toEqual(["/api/recordings/5/download?sides=mixed", "/api/recordings/5/download?sides=separate"]);
    await userEvent.click(within(player).getByRole("button", { name: en["common.delete"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.delete"] }));
    await screen.findByText(en["recordings.empty"]);
    expect(sent).toEqual([{ key: "DELETE" }]);
  });

  it("asks about the law before all calls are recorded", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/recordings");
    expect(await screen.findByTestId("recording-state")).toHaveTextContent(en["recordings.isOff"]);
    await userEvent.click(screen.getByRole("button", { name: en["recordings.settings"] }));
    const form = await screen.findByTestId("form-panel");
    await userEvent.click(within(form).getByRole("switch"));
    await userEvent.click(within(form).getByRole("button", { name: en["common.save"] }));
    expect(within(form).getByText(en["errors.recording.law_not_confirmed"])).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(within(form).getByRole("checkbox", { name: en["recordings.lawConfirm"] }));
    await userEvent.click(within(form).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.getByTestId("recording-state")).toHaveTextContent("All calls are recorded."));
    expect(sent).toEqual([{ key: "PUT", body: { all: true, keep_days: 90, max_gb: 20, law_confirmed: true } }]);
  });

  it("says when there is no room", async () => {
    backend(ADMIN, { all: true, level: "limit" });
    renderAt("/recordings");
    expect(await screen.findByTestId("recording-state")).toHaveTextContent(en["recordings.level.limit"]);
  });

  it("is not there for an operator: no menu entry, no page, no column and no filter", async () => {
    const { calls } = backend(OPERATOR);
    renderAt("/calls?recorded=true");
    await screen.findByTestId("call-7");
    expect(screen.queryByText(en["nav.recordings"])).not.toBeInTheDocument();
    expect(screen.queryByText(en["recordings.only"])).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Play/ })).not.toBeInTheDocument();
    expect(calls.some((c) => c.includes("recorded"))).toBe(false);
  });

  it("plays from the call records too", async () => {
    backend(ADMIN);
    renderAt("/calls");
    await userEvent.click(within(await screen.findByTestId("call-7")).getByRole("button", { name: /^Play/ }));
    expect(await screen.findByTestId("player")).toBeInTheDocument();
  });
});

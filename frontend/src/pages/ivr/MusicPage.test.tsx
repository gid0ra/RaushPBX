import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import type { Music } from "../../api/music";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const MB = 1024 * 1024;
const T = (id: number, label: string) => ({ id, label, duration_ms: 90_000, bytes: 1.5 * MB });

function backend(me: object) {
  const sent: { key: string; body: unknown }[] = [];
  const json = (init?: RequestInit) => JSON.parse(String(init?.body));
  const calm: Music = { id: 1, name: "Calm", shuffle: false, tracks: [T(11, "One"), T(12, "Two")], queues: ["2200"], hold: false };
  const fresh: Music = { id: 2, name: "Fresh", shuffle: false, tracks: [], queues: [], hold: false };
  const handpan: Music = {
    id: 9, name: "Handpan", shuffle: false, tracks: [], queues: [], hold: true,
    ready: { names: { en: "Handpan", fa: "هنگ‌درام" }, duration_ms: 120_000 },
  };
  const state = { music: [calm, handpan], hold: null as number | null };
  const library = () => ({ music: state.music, hold_music_id: state.hold, new_queue_music_id: null, used_bytes: 3 * MB, max_bytes: 100 * MB });
  fakeApi({
    "GET /auth/me": { status: 200, body: me },
    "GET /music": () => ({ status: 200, body: library() }),
    "POST /music": (init) => {
      sent.push({ key: "create", body: json(init) });
      state.music = [calm, fresh, handpan];
      return { status: 201, body: fresh };
    },
    "PUT /music/hold": (init) => {
      sent.push({ key: "hold", body: json(init) });
      state.hold = json(init).music_id;
      return { status: 200, body: library() };
    },
    "PATCH /music/1": (init) => {
      sent.push({ key: "change", body: json(init) });
      return { status: 200, body: calm };
    },
    "DELETE /music/1": { status: 409, body: { error: { code: "music.in_use", message: "" } } },
    "POST /music/2/tracks": (init) => {
      const file = (init?.body as FormData).get("file") as File;
      sent.push({ key: "track", body: file.name });
      if (file.name === "bad.mp3") return { status: 422, body: { error: { code: "music.silent", message: "" } } };
      return { status: 201, body: fresh };
    },
  });
  return sent;
}

function show() {
  window.history.pushState({}, "", "/music");
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Hold music page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("shows tracks, where the music is used and the space", async () => {
    backend(ADMIN);
    show();
    const card = await screen.findByTestId("music-1");
    expect(within(card).getByText("Queue 2200")).toBeInTheDocument();
    expect(within(card).getByText("Tracks: 2 · 3:00 · 3 MB")).toBeInTheDocument();
    expect(within(card).getByLabelText("Play One")).toHaveAttribute("src", "/api/music/1/tracks/11/audio");
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuetext", "3 of 100 MB");
  });

  it("offers ready-made music without a way to change it", async () => {
    backend(ADMIN);
    show();
    const ready = await screen.findByTestId("music-ready");
    expect(within(ready).getByLabelText("Play Handpan")).toHaveAttribute("src", "/api/music/9/audio");
    expect(within(ready).getByText("2:00")).toBeInTheDocument();
    expect(within(ready).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Handpan" })).toBeInTheDocument();
    await act(() => i18n.changeLanguage("fa"));
    expect(screen.getByRole("option", { name: "هنگ‌درام" })).toBeInTheDocument();
  });

  it("saves the music for hold at once", async () => {
    const sent = backend(ADMIN);
    show();
    const select = await screen.findByLabelText(en["music.hold"]);
    await userEvent.selectOptions(select, "Calm");
    expect(await screen.findByText(en["music.saved"])).toBeInTheDocument();
    await userEvent.selectOptions(select, en["music.standard"]);
    await waitFor(() => expect(sent.map((s) => s.body)).toEqual([{ music_id: 1 }, { music_id: null }]));
  });

  it("changes order and shuffle", async () => {
    const sent = backend(ADMIN);
    show();
    expect(await screen.findByLabelText("Move One up")).toBeDisabled();
    await userEvent.click(screen.getByLabelText("Move One down"));
    await waitFor(() => expect(screen.getByLabelText(en["music.shuffle"])).toBeEnabled());
    await userEvent.click(screen.getByLabelText(en["music.shuffle"]));
    await waitFor(() => expect(sent.map((s) => s.body)).toEqual([{ tracks: [12, 11] }, { shuffle: true }]));
  });

  it("goes on from new music to its tracks, and names the file that failed", async () => {
    const sent = backend(ADMIN);
    show();
    await userEvent.click(await screen.findByRole("button", { name: en["music.create"] }));
    await userEvent.type(screen.getByLabelText(en["sounds.field.label"]), "Fresh");
    await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
    const input = await screen.findByLabelText(en["music.files"]);
    expect(screen.getByText(en["music.rights"])).toBeInTheDocument();
    const file = (name: string) => new File(["x"], name, { type: "audio/mpeg" });
    await userEvent.upload(input, [file("good.mp3"), file("bad.mp3")]);
    await userEvent.click(screen.getByRole("button", { name: en["sounds.upload"] }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`bad.mp3 was not added: ${en["errors.music.silent"]}`);
    expect(sent.filter((s) => s.key === "track").map((s) => s.body)).toEqual(["good.mp3", "bad.mp3"]);
  });

  it("says why music in use stays", async () => {
    backend(ADMIN);
    show();
    const card = await screen.findByTestId("music-1");
    await userEvent.click(within(card).getByRole("button", { name: en["common.delete"] }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.delete"] }));
    expect(await within(dialog).findByText(en["errors.music.in_use"])).toBeInTheDocument();
  });

  it("lets an operator only listen", async () => {
    backend(OPERATOR);
    show();
    expect(await screen.findByLabelText("Play One")).toBeInTheDocument();
    expect(screen.getByLabelText(en["music.hold"])).toBeDisabled();
    expect(screen.getByLabelText(en["music.shuffle"])).toBeDisabled();
    for (const name of [en["music.create"], en["music.add"], en["common.delete"]]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });
});

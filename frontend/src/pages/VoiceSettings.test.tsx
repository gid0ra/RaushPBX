import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import en from "../../locales/en.json";
import i18n, { initI18n } from "../i18n";
import { fakeApi } from "../test/fakeApi";
import { VoiceSettings } from "./VoiceSettings";

const VOICES = [
  { id: "asterisk-en", language: "en", names: { en: "Standard voice" }, gender: null, preselected: true },
  { id: "xx-a", language: "fa", names: { en: "Voice A" }, gender: null, preselected: false },
  { id: "xx-b", language: "fa", names: { en: "Voice B" }, gender: null, preselected: true },
];

beforeEach(async () => {
  initI18n();
  await act(() => i18n.changeLanguage("en"));
});

it("chooses a language, listens to its voices one at a time and saves", async () => {
  const saved: unknown[] = [];
  fakeApi({
    "GET /prompts": { status: 200, body: { voice: "asterisk-en", voices: VOICES, suggest: false } },
    "PUT /prompts": (init) => {
      saved.push(JSON.parse(String(init?.body)));
      return { status: 200, body: { voice: "xx-a", voices: VOICES, suggest: false } };
    },
  });
  const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  const pause = vi.spyOn(HTMLMediaElement.prototype, "pause").mockReturnValue();
  const { container } = render(
    <QueryClientProvider client={new QueryClient()}>
      <VoiceSettings />
    </QueryClientProvider>,
  );
  expect(await screen.findByRole("radio", { name: "Standard voice" })).toBeChecked();
  await userEvent.selectOptions(screen.getByLabelText(en["prompts.language"]), "fa");
  expect(screen.getByRole("radio", { name: "Voice B" })).toBeChecked(); // offered first

  await userEvent.click(screen.getByRole("button", { name: "Listen to a sample: Voice B" }));
  await userEvent.click(screen.getByRole("button", { name: "Listen to a sample: Voice A" }));
  expect(play).toHaveBeenCalledTimes(2);
  expect(container.querySelectorAll("audio")).toHaveLength(1);
  expect(container.querySelector("audio")).toHaveAttribute("src", "/api/prompts/samples/xx-a");
  expect(screen.getAllByRole("button", { name: /Stop the sample/ })).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Stop the sample: Voice A" }));
  expect(pause).toHaveBeenCalled();

  play.mockRejectedValueOnce(new Error("no"));
  await userEvent.click(screen.getByRole("button", { name: "Listen to a sample: Voice A" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(en["prompts.sampleFailed"]);

  await userEvent.click(screen.getByRole("radio", { name: "Voice A" }));
  await userEvent.click(screen.getByRole("button", { name: en["common.save"] }));
  expect(await screen.findByRole("status")).toHaveTextContent(en["prompts.saved"]);
  expect(saved).toEqual([{ voice: "xx-a" }]);
});

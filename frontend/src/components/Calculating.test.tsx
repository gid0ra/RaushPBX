import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../locales/en.json";
import i18n, { initI18n } from "../i18n";
import { Calculating, DownloadButton } from "./Calculating";

beforeEach(async () => {
  await initI18n();
  await i18n.changeLanguage("en");
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Calculating", () => {
  it("says so only after a moment, and stops with the answer", () => {
    vi.useFakeTimers();
    const { rerender } = render(<Calculating busy />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    act(() => vi.advanceTimersByTime(1100));
    expect(screen.getByRole("status")).toHaveTextContent(en["reports.calculating"]);
    rerender(<Calculating busy={false} />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
});

describe("Download button", () => {
  it("waits for the file, then saves it under its name", async () => {
    let answer: (r: Response) => void = () => {};
    const fetched = vi.fn(() => new Promise<Response>((resolve) => (answer = resolve)));
    vi.stubGlobal("fetch", fetched);
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const saved: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push(this.download);
    });
    render(<DownloadButton url="/api/x.xlsx" name="x.xlsx" label="Save" />);
    const button = screen.getByRole("button", { name: "Save" });
    await userEvent.click(button);
    expect(button).toBeDisabled();
    await waitFor(() => expect(button).toHaveTextContent(en["reports.calculatingFile"]), { timeout: 2000 });
    act(() => answer(new Response("file")));
    await waitFor(() => expect(saved).toEqual(["x.xlsx"]));
    expect(button).toBeEnabled();
    expect(button).toHaveTextContent("Save");
    expect(fetched).toHaveBeenCalledTimes(1);
    click.mockRestore();
  });

  it("says why there is no file", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ error: { code: "report.busy" } }), { status: 503 })),
    );
    render(<DownloadButton url="/api/x.xlsx" name="x.xlsx" label="Save" />);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(en["errors.report.busy"]);
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });
});

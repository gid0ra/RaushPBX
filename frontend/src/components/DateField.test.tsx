import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import fa from "../../locales/fa.json";
import i18n, { initI18n } from "../i18n";
import { addMonths, fromShamsi, monthLength, parseShamsi, toShamsi, weekday } from "../shamsi";
import { DateField } from "./DateField";

describe("Shamsi calendar", () => {
  it.each([
    ["2026-03-20", 1404, 12, 29],
    ["2026-03-21", 1405, 1, 1], // Nowruz
    ["2025-03-20", 1403, 12, 30], // last day of a leap year
    ["2025-03-21", 1404, 1, 1],
    ["2024-03-20", 1403, 1, 1], // Nowruz on 20 March
    ["2026-09-22", 1405, 6, 31],
    ["2026-09-23", 1405, 7, 1],
    ["2026-12-29", 1405, 10, 8],
    ["2027-01-01", 1405, 10, 11],
  ])("%s is %i/%i/%i, both ways", (iso, year, month, day) => {
    expect(toShamsi(iso)).toEqual({ year, month, day });
    expect(fromShamsi({ year, month, day })).toBe(iso);
  });

  it("gives every day of 30 years back unchanged", () => {
    for (let ms = Date.UTC(2010, 0, 1); ms < Date.UTC(2040, 0, 1); ms += 86_400_000) {
      const iso = new Date(ms).toISOString().slice(0, 10);
      const s = toShamsi(iso);
      if (!s || fromShamsi(s) !== iso) throw new Error(iso);
    }
  });

  it("knows leap years and refuses days that do not exist", () => {
    expect([1399, 1402, 1403, 1404, 1405, 1408].map((y) => monthLength(y, 12))).toEqual([30, 29, 30, 29, 29, 30]);
    expect(fromShamsi({ year: 1404, month: 12, day: 30 })).toBeNull();
    expect(fromShamsi({ year: 1405, month: 7, day: 31 })).toBeNull();
    expect(addMonths({ year: 1403, month: 12, day: 30 }, 12)).toEqual({ year: 1404, month: 12, day: 29 });
    expect(addMonths({ year: 1405, month: 1, day: 31 }, -1)).toEqual({ year: 1404, month: 12, day: 29 });
  });

  it("reads typed dates in every kind of digits", () => {
    for (const text of ["1405/10/8", "۱۴۰۵/۱۰/۰۸", "١٤٠٥-١٠-٨", " 1405.10.08 "]) expect(parseShamsi(text)).toBe("2026-12-29");
    for (const text of ["1405/13/1", "1404/12/30", "2026-12-29", "1405/10", "x"]) expect(parseShamsi(text)).toBeNull();
    expect(weekday("2026-12-26")).toBe(0); // Saturday
  });
});

function Holder({ start, onChange }: { start: string; onChange: (iso: string) => void }) {
  const [value, setValue] = useState(start);
  return (
    <>
      <label htmlFor="d">{"day"}</label>
      <DateField id="d" value={value} onChange={(iso) => { setValue(iso); onChange(iso); }} />
    </>
  );
}

describe("Date field", () => {
  beforeEach(async () => {
    localStorage.clear();
    await initI18n();
    await i18n.changeLanguage("fa");
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("is the browser's own field in English", async () => {
    await i18n.changeLanguage("en");
    render(<Holder start="2026-12-29" onChange={vi.fn()} />);
    expect(screen.getByLabelText("day")).toHaveAttribute("type", "date");
  });

  it("takes a typed Shamsi date and gives an ISO date; what is no date goes back", async () => {
    const onChange = vi.fn();
    render(<Holder start="2026-12-29" onChange={onChange} />);
    const field = screen.getByLabelText("day");
    expect(field).toHaveValue("۱۴۰۵/۱۰/۰۸");
    await userEvent.clear(field);
    expect(onChange).toHaveBeenLastCalledWith("");
    await userEvent.type(field, "1406/1/1");
    expect(onChange).toHaveBeenLastCalledWith("2027-03-21");
    await userEvent.type(field, "/x");
    await userEvent.tab();
    expect(field).toHaveValue("۱۴۰۶/۰۱/۰۱");
  });

  it("chooses with the keyboard, over the end of the year", async () => {
    const onChange = vi.fn();
    render(<Holder start="2026-03-20" onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: fa["date.open"] }));
    const calendar = screen.getByRole("dialog", { name: fa["date.calendar"] });
    expect(within(calendar).getByText("اسفند ۱۴۰۴")).toBeInTheDocument();
    await userEvent.keyboard("{ArrowLeft}");
    expect(within(calendar).getByText("فروردین ۱۴۰۵")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "شنبه ۱ فروردین ۱۴۰۵" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(onChange).toHaveBeenLastCalledWith("2026-03-21");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: fa["date.open"] })).toHaveFocus();
  });

  it("marks today by the clock of this device, also just after midnight", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 2, 21, 0, 1) });
    render(<Holder start="" onChange={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: fa["date.open"] }));
    const today = screen.getByRole("button", { current: "date" });
    expect(today).toHaveTextContent("۱");
    expect(screen.getByText("فروردین ۱۴۰۵")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

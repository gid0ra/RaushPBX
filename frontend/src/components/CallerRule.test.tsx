import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it } from "vitest";

import { type Callers, callersError } from "../api/callers";
import { AuthProvider } from "../auth";
import i18n, { initI18n } from "../i18n";
import { ADMIN, fakeApi } from "../test/fakeApi";
import { CallerRule, useCallerText } from "./CallerRule";
import { MembersEditor } from "./MembersEditor";

const person = (number: string, display_name: string, limited = false) => ({
  number,
  display_name,
  enabled: true,
  voicemail: false,
  limited,
});
const PEOPLE = [person("1001", "CEO", true), person("1002", "Secretary"), person("1003", "Sales")];

let last: Callers | null;

function Form({ voicemail, start }: { voicemail: boolean; start: Callers | null }) {
  const [rule, setRule] = useState(start);
  const text = useCallerText();
  return (
    <>
      <CallerRule
        id="c"
        number="1001"
        voicemail={voicemail}
        value={rule}
        onChange={(changed) => {
          last = changed;
          setRule(changed);
        }}
        error={callersError(rule)}
      />
      <output>{rule && Object.values(text(rule)).join(" | ")}</output>
    </>
  );
}

function show({ voicemail = false, start = null as Callers | null, members = ["1003"] } = {}) {
  fakeApi({
    "GET /auth/me": { status: 200, body: ADMIN },
    "GET /names": {
      status: 200,
      body: {
        extensions: PEOPLE,
        groups: [{ number: "2100", name: "Board" }],
        sounds: [
          { id: 7, label: "Not today", duration_ms: 1000 },
          { id: 8, label: "Empty", duration_ms: null },
        ],
      },
    },
    "GET /queues": { status: 200, body: [{ number: "2200", name: "Help", members }] },
    "GET /ring-groups": { status: 200, body: [{ number: "2100", name: "Board", members: ["1002"] }] },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthProvider>
        <Form voicemail={voicemail} start={start} />
      </AuthProvider>
    </QueryClientProvider>,
  );
}

const user = userEvent.setup();
const choose = (label: string, option: string) => user.selectOptions(screen.getByLabelText(label), option);

describe("who may call", () => {
  beforeEach(async () => {
    await initI18n();
    await i18n.changeLanguage("en");
  });

  it("starts with everyone and keeps what was chosen", async () => {
    show({ voicemail: true });
    expect(screen.getByLabelText("Who may call")).toHaveValue("all");
    expect(screen.queryByTestId("c-details")).toBeNull();
    await choose("Who may call", "Chosen people");
    expect(last).toEqual({ extensions: [], groups: [], other: { type: "voicemail" }, outside: null });
    await screen.findByRole("option", { name: "1002 · Secretary" });
    // Not the extension itself.
    expect(within(screen.getByLabelText("Extension or ring group to add")).queryByText(/1001/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Add" }));
    await choose("Extension or ring group to add", "2100");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(last).toMatchObject({ extensions: ["1002"], groups: ["2100"] });
    await user.click(screen.getByRole("button", { name: "Remove 1002" }));
    expect(last).toMatchObject({ extensions: [], groups: ["2100"] });
    await choose("Who may call", "Everyone");
    expect(last).toBeNull();
    await choose("Who may call", "Chosen people");
    expect(last).toMatchObject({ groups: ["2100"] });
  });

  it("offers the person who answers instead a way to transfer", async () => {
    show();
    await choose("Who may call", "Chosen people");
    await screen.findByRole("option", { name: "1003 · Sales" });
    expect(screen.getAllByRole("option", { name: "Voicemail of this extension (off)" })[0]).toBeDisabled();
    await choose("Everyone else goes to", "Another extension");
    expect(last?.other).toEqual({ type: "extension", target: "1002" });
    expect(screen.getByTestId("callers-not-allowed")).toHaveTextContent("1002 · Secretary is not in the list");
    await user.click(screen.getByRole("button", { name: "Add to the list" }));
    expect(last?.extensions).toEqual(["1002"]);
    expect(screen.queryByTestId("callers-not-allowed")).toBeNull();
  });

  it("knows the members of a chosen group", async () => {
    show({ start: { extensions: [], groups: ["2100"], other: { type: "extension", target: "1002" }, outside: null } });
    expect(await screen.findByText("Ring group 2100 · Board")).toBeInTheDocument();
    await choose("Everyone else goes to: which extension", "1003 · Sales");
    expect(await screen.findByTestId("callers-not-allowed")).toHaveTextContent("1003");
    await choose("Everyone else goes to: which extension", "1002 · Secretary");
    expect(screen.queryByTestId("callers-not-allowed")).toBeNull();
  });

  it("has its own place for calls from outside", async () => {
    show();
    await choose("Who may call", "Chosen people");
    expect(screen.getByLabelText("Calls from outside")).toHaveDisplayValue("Same as everyone else");
    await choose("Calls from outside", "Ring this extension");
    expect(last?.outside).toEqual({ type: "allow" });
    await choose("Calls from outside", "A message, then hang up");
    await screen.findAllByRole("option", { name: "Not today" });
    expect(screen.queryByRole("option", { name: "Empty" })).toBeNull();
    await choose("Calls from outside: which message", "Not today");
    expect(last?.outside).toEqual({ type: "announcement", target: "7" });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Nobody is chosen yet. | A message, then hang up | Message “Not today”",
    );
    await choose("Calls from outside: which message", "Standard message");
    expect(last?.outside).toEqual({ type: "announcement" });
  });

  it("names the queues of the extension before it is saved", async () => {
    show({ members: ["1001"] });
    await choose("Who may call", "Chosen people");
    await waitFor(() => expect(screen.getByTestId("c-details")).toHaveTextContent("This extension is in a queue (Help)"));
  });

  it("needs an extension to send callers to", () => {
    const rule: Callers = { extensions: [], groups: [], other: { type: "voicemail" }, outside: null };
    expect(callersError(null)).toBeUndefined();
    expect(callersError(rule)).toBeUndefined();
    expect(callersError({ ...rule, outside: { type: "extension", target: "" } })).toBe("destination.needed");
  });

  it("keeps such an extension out of a queue, and says why", () => {
    const props = { id: "m", label: "Members", help: "", members: [], extensions: PEOPLE, onChange: () => {} };
    const { rerender } = render(<MembersEditor {...props} noLimited />);
    expect(screen.queryByRole("option", { name: /1001/ })).toBeNull();
    expect(screen.getByTestId("m-limited")).toHaveTextContent("cannot be members: 1001");
    rerender(<MembersEditor {...props} />);
    expect(screen.getByRole("option", { name: /1001/ })).toBeInTheDocument();
  });
});

import { QueryClient } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import en from "../../../locales/en.json";
import { nextFree, validateGroup, validateQueue } from "../../api/queues";
import { App } from "../../App";
import i18n, { initI18n } from "../../i18n";
import { ADMIN, fakeApi, OPERATOR } from "../../test/fakeApi";

const NOW = "2026-12-23T00:00:00Z";
const E = (number: string, display_name: string) => ({ number, display_name, enabled: true, call_permission: "national", outbound_caller_id: null, created_at: NOW, updated_at: NOW });

function backend(me: object, settings: object = {}) {
  const groups = new Map<string, Record<string, unknown>>();
  const queues = new Map<string, Record<string, unknown>>([
    ["2200", { number: "2200", name: "Support", members: ["1001"], strategy: "rrmemory", ring_time: 20, max_wait: 300,
      max_callers: 0, wrapup_time: 0, music: true, announce: "off", fallback: { type: "group", target: "2100" },
      created_at: NOW, updated_at: NOW }],
  ]);
  const sent: { key: string; body: unknown }[] = [];
  const json = (init?: RequestInit) => JSON.parse(String(init?.body));
  fakeApi({
    "GET /music": {
      status: 200,
      body: {
        music: [
          { id: 7, name: "Calm", shuffle: false, tracks: [{ id: 1, label: "One", duration_ms: 1000, bytes: 1 }], queues: [], hold: false },
          { id: 8, name: "Empty", shuffle: false, tracks: [], queues: [], hold: false },
        ],
        hold_music_id: null,
        new_queue_music_id: 7,
        used_bytes: 1,
        max_bytes: 100,
      },
    },
    "GET /auth/me": { status: 200, body: me },
    "GET /settings/calls": { status: 200, body: { survey: true, survey_missing: [], ...settings } },
    "GET /extensions": { status: 200, body: { items: [E("1001", "Reception"), E("1002", "Sales"), E("1003", "Boss")], total: 3, page: 1, page_size: 200 } },
    "GET /menus": { status: 200, body: [] },
    "GET /ring-groups": () => ({ status: 200, body: [...groups.values()] }),
    "POST /ring-groups": (init) => {
      const body = json(init);
      sent.push({ key: "POST /ring-groups", body });
      groups.set(body.number, { ...body, created_at: NOW, updated_at: NOW });
      return { status: 201, body: groups.get(body.number) };
    },
    "GET /queues": () => ({ status: 200, body: [...queues.values()] }),
    "PUT /queues/2200": (init) => {
      const body = json(init);
      sent.push({ key: "PUT /queues/2200", body });
      queues.set("2200", { ...body, number: "2200", created_at: NOW, updated_at: NOW });
      return { status: 200, body: queues.get("2200") };
    },
    "DELETE /queues/2200": { status: 409, body: { error: { code: "queue.in_use", message: "" } } },
  });
  return { sent, groups };
}

function renderAt(path: string) {
  window.history.pushState({}, "", path);
  return render(<App queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })} />);
}

describe("Ring groups page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("creates a group with ordered members and a queue as fallback", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/ring-groups");
    await screen.findByText(en["groups.empty"]);
    await userEvent.click(screen.getByRole("button", { name: en["groups.create"] }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByLabelText(en["groups.field.number"])).toHaveValue("2100");
    await userEvent.type(within(dialog).getByLabelText(en["groups.field.name"]), "Sales team");
    // Saving without members shows the error.
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["members.needed"])).toBeInTheDocument();

    const add = within(dialog).getByRole("button", { name: en["members.add"] });
    await userEvent.selectOptions(within(dialog).getByLabelText(en["members.addLabel"]), "1002");
    await userEvent.click(add);
    await userEvent.click(add); // the first free one: 1001
    await userEvent.click(within(dialog).getByRole("button", { name: "Move 1001 up" }));
    await userEvent.selectOptions(within(dialog).getByLabelText(en["groups.field.strategy"]), "hunt");
    expect(within(dialog).getByText(en["groups.form.ringTimeHelpEach"])).toBeInTheDocument();
    await userEvent.clear(within(dialog).getByLabelText(en["groups.field.ringTime"]));
    await userEvent.type(within(dialog).getByLabelText(en["groups.field.ringTime"]), "15");
    await userEvent.selectOptions(within(dialog).getByLabelText(en["groups.field.fallback"]), "queue");
    await waitFor(() =>
      expect(within(dialog).getByRole("combobox", { name: "If nobody answers: which queue" })).toHaveValue("2200"),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent[0]).toEqual({
      key: "POST /ring-groups",
      body: {
        number: "2100",
        name: "Sales team",
        members: ["1001", "1002"],
        strategy: "hunt",
        ring_time: 15,
        fallback: { type: "queue", target: "2200" },
      },
    });
    const row = await screen.findByTestId("group-2100");
    expect(row).toHaveTextContent("1001 · Reception, 1002 · Sales");
    expect(row).toHaveTextContent("15 s each");
    expect(row).toHaveTextContent("Queue 2200 · Support");
  });

  it("operator only reads", async () => {
    backend(OPERATOR);
    renderAt("/ring-groups");
    await screen.findByText(en["groups.empty"]);
    expect(screen.queryByRole("button", { name: en["groups.create"] })).not.toBeInTheDocument();
  });
});

describe("Queues page", () => {
  beforeEach(async () => {
    initI18n();
    await act(() => i18n.changeLanguage("en"));
  });

  it("asks before changes are lost, and sends a switch that was turned off", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/queues");
    const row = await screen.findByTestId("queue-2200");
    await userEvent.click(within(row).getByRole("button", { name: en["common.edit"] }));
    const form = await screen.findByTestId("form-panel");
    await userEvent.click(within(form).getByRole("switch", { name: en["queues.field.music"] }));
    expect(within(form).getByRole("status")).toHaveTextContent(en["unsaved.short"]);
    // The list stays usable, but another form opens only after the question.
    await userEvent.click(screen.getByRole("button", { name: en["queues.create"] }));
    await userEvent.click(await screen.findByRole("button", { name: en["unsaved.stay"] }));
    expect(within(form).getByRole("switch", { name: en["queues.field.music"] })).not.toBeChecked();
    await userEvent.click(within(form).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByTestId("form-panel")).not.toBeInTheDocument());
    expect(sent[0].body).toMatchObject({ music: false });
  });

  it("switches the survey of a queue on", async () => {
    const { sent } = backend(ADMIN, { survey: false });
    renderAt("/queues");
    await userEvent.click(within(await screen.findByTestId("queue-2200")).getByRole("button", { name: en["common.edit"] }));
    const form = await screen.findByRole("dialog");
    expect(within(form).queryByText(en["queues.form.surveyOff"])).not.toBeInTheDocument();
    await userEvent.click(within(form).getByRole("switch", { name: en["queues.field.survey"] }));
    // It does nothing while the main switch is off.
    expect(await within(form).findByText(en["queues.form.surveyOff"])).toBeInTheDocument();
    expect(within(form).getByRole("link", { name: en["queues.form.surveyOffLink"] })).toHaveAttribute("href", "/routes");
    await userEvent.click(within(form).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(sent[0]?.body).toMatchObject({ survey: true }));
  });

  it("does not offer a survey the voice cannot play", async () => {
    backend(ADMIN, { survey_missing: ["rpbx-survey-ask"] });
    renderAt("/queues");
    await userEvent.click(within(await screen.findByTestId("queue-2200")).getByRole("button", { name: en["common.edit"] }));
    const form = await screen.findByRole("dialog");
    expect(await within(form).findByText(en["queues.form.surveyNoVoice"])).toBeInTheDocument();
    expect(within(form).getByRole("switch", { name: en["queues.field.survey"] })).toBeDisabled();
  });

  it("edits a queue and shows a refused delete", async () => {
    const { sent } = backend(ADMIN);
    renderAt("/queues");
    const row = await screen.findByTestId("queue-2200");
    expect(row).toHaveTextContent(en["queues.strategy.rrmemory"]);
    expect(row).toHaveTextContent("300 s");
    await userEvent.click(within(row).getByRole("button", { name: en["common.edit"] }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByLabelText(en["queues.field.number"])).not.toBeInTheDocument();
    await userEvent.clear(within(dialog).getByLabelText(en["queues.field.maxWait"]));
    await userEvent.type(within(dialog).getByLabelText(en["queues.field.maxWait"]), "5");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    expect(within(dialog).getByText(en["queues.form.maxWaitInvalid"])).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText(en["queues.field.maxWait"]), "0");
    await waitFor(() => expect(within(dialog).getByRole("option", { name: "Calm" })).toBeInTheDocument());
    // Music without a track cannot be chosen.
    expect(within(dialog).queryByRole("option", { name: "Empty" })).not.toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText(en["queues.field.whichMusic"]), "Calm");
    await userEvent.click(within(dialog).getByLabelText(en["queues.field.music"]));
    expect(within(dialog).queryByLabelText(en["queues.field.whichMusic"])).not.toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText(en["queues.field.announcePosition"]), "busy");
    expect(within(dialog).getByText(en["queues.announceHelp.busy"])).toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText(en["members.addLabel"]), "1003");
    await userEvent.click(within(dialog).getByRole("button", { name: en["members.add"] }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove 1001" }));
    await userEvent.selectOptions(within(dialog).getByLabelText(en["queues.field.fallback"]), "hangup");
    await userEvent.click(within(dialog).getByRole("button", { name: en["common.save"] }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent[0]).toEqual({
      key: "PUT /queues/2200",
      body: {
        name: "Support",
        members: ["1003"],
        strategy: "rrmemory",
        ring_time: 20,
        max_wait: 50,
        max_callers: 0,
        wrapup_time: 0,
        music: false,
        music_id: 7,
        announce: "busy",
        recording: "default",
        survey: false,
        fallback: { type: "hangup" },
      },
    });

    await userEvent.click(within(await screen.findByTestId("queue-2200")).getByRole("button", { name: en["common.delete"] }));
    const confirm = await screen.findByRole("dialog");
    await userEvent.click(within(confirm).getByRole("button", { name: en["common.delete"] }));
    expect(await within(confirm).findByText(en["errors.queue.in_use"])).toBeInTheDocument();
  });
});

describe("validation", () => {
  it("checks ring groups and queues", () => {
    const fallback = { type: "hangup" as const };
    expect(validateGroup({ number: "2100", name: "A", members: ["1001"], ringTime: "20", fallback })).toEqual({});
    expect(validateGroup({ number: "2200", name: "", members: [], ringTime: "4", fallback: { type: "queue" } })).toEqual({
      number: "groups.form.numberInvalid",
      name: "trunks.form.labelInvalid",
      members: "members.needed",
      ringTime: "groups.form.ringTimeInvalid",
      fallback: "destination.needed",
    });
    const ok = { number: "2200", name: "Q", members: ["1001"], ringTime: "20", maxWait: "300", maxCallers: "0", wrapupTime: "0", fallback };
    expect(validateQueue(ok)).toEqual({});
    expect(validateQueue({ ...ok, number: "2300", maxWait: "3601", maxCallers: "101", wrapupTime: "x" })).toEqual({
      number: "queues.form.numberInvalid",
      maxWait: "queues.form.maxWaitInvalid",
      maxCallers: "queues.form.maxCallersInvalid",
      wrapupTime: "queues.form.wrapupInvalid",
    });
  });

  it("finds the next free number", () => {
    expect(nextFree([], 2100, 2199)).toBe("2100");
    expect(nextFree(["2100", "2101"], 2100, 2199)).toBe("2102");
    expect(nextFree(["2100"], 2100, 2100)).toBe("");
  });
});

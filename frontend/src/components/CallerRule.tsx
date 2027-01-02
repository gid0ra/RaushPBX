import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type CallerPlace, type Callers, PLACES } from "../api/callers";
import { useNameList } from "../api/names";
import { callQueuesApi, ringGroupsApi } from "../api/queues";
import { useAuth } from "../auth";
import { btn, inputClass } from "./Dialog";
import { Field, note } from "./Form";
import { wide } from "./FormPanel";

const SAME = "same";
const ALLOW = "allow";

function useLists() {
  const extensions = useNameList("extensions").data ?? [];
  const groups = useNameList("groups").data ?? [];
  const sounds = useNameList("sounds").data ?? [];
  const named = (list: { value: string; name: string }[], value: string) =>
    `${value} · ${list.find((x) => x.value === value)?.name ?? "?"}`;
  const people = extensions.map((e) => ({ value: e.number, name: e.display_name }));
  const teams = groups.map((g) => ({ value: g.number, name: g.name }));
  return {
    people,
    teams,
    sounds: sounds.filter((s) => s.duration_ms !== null).map((s) => ({ value: String(s.id), name: s.label })),
    person: (n: string) => named(people, n),
    team: (n: string) => named(teams, n),
    sound: (id: string) => sounds.find((s) => String(s.id) === id)?.label ?? "?",
  };
}

type Lists = ReturnType<typeof useLists>;

/** Who may call one extension, for a form with `fields`: a choice, and its details under it. */
export function CallerRule({
  id,
  number,
  voicemail,
  value,
  onChange,
  error,
}: {
  id: string;
  /** Of an extension that exists already. */
  number?: string;
  /** The extension has a mailbox. */
  voicemail: boolean;
  value: Callers | null;
  onChange: (rule: Callers | null) => void;
  /** Translation key of the error. */
  error?: string;
}) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const lists = useLists();
  // What was chosen before "everybody" comes back with "chosen people".
  const [kept, setKept] = useState<Callers>(
    value ?? { extensions: [], groups: [], other: { type: voicemail ? "voicemail" : "announcement" }, outside: null },
  );
  const queues = useQuery({
    queryKey: ["queues", "list"],
    queryFn: callQueuesApi.list,
    enabled: !!value && !!number && can("queues.view"),
  });
  const inQueues = queues.data?.filter((q) => number && q.members.includes(number)) ?? [];

  return (
    <>
      <Field id={id} label={t("callers.rule")} help={t(value ? "callers.help.chosen" : "callers.help.all")}>
        <select
          id={id}
          className={inputClass}
          value={value ? "chosen" : "all"}
          aria-describedby={`${id}-help`}
          onChange={(e) => {
            if (value) setKept(value);
            onChange(e.target.value === "all" ? null : kept);
          }}
        >
          <option value="all">{t("callers.rule.all")}</option>
          <option value="chosen">{t("callers.rule.chosen")}</option>
        </select>
      </Field>
      {value && (
        <div className={`${wide} space-y-3 rounded-md border border-line p-3`} data-testid={`${id}-details`}>
          {inQueues.length > 0 && (
            <p className={note.warn}>
              {t("callers.inQueue", { queues: inQueues.map((q) => q.name || q.number).join(t("members.separator")) })}
            </p>
          )}
          <Allowed id={id} number={number} rule={value} lists={lists} onChange={onChange} />
          <Place
            id={`${id}-other`}
            label={t("callers.other")}
            number={number}
            voicemail={voicemail}
            value={value.other}
            lists={lists}
            onChange={(other) => onChange({ ...value, other: other as CallerPlace })}
          />
          <NotAllowed rule={value} lists={lists} onChange={onChange} />
          <Place
            id={`${id}-outside`}
            label={t("callers.outside")}
            number={number}
            voicemail={voicemail}
            outside
            value={value.outside}
            lists={lists}
            onChange={(outside) => onChange({ ...value, outside })}
          />
          {error && (
            <p className="text-[0.8125rem] text-bad" role="alert">
              {t(error)}
            </p>
          )}
        </div>
      )}
    </>
  );
}

/** The chosen extensions and ring groups. */
function Allowed({
  id,
  number,
  rule,
  lists,
  onChange,
}: {
  id: string;
  number?: string;
  rule: Callers;
  lists: Lists;
  onChange: (rule: Callers) => void;
}) {
  const { t } = useTranslation();
  const [pick, setPick] = useState("");
  const people = lists.people.filter((p) => p.value !== number && !rule.extensions.includes(p.value));
  const teams = lists.teams.filter((g) => !rule.groups.includes(g.value));
  const free = [...people, ...teams];
  const chosen = free.some((x) => x.value === pick) ? pick : (free[0]?.value ?? "");
  const isTeam = teams.some((g) => g.value === chosen);
  const rows = [
    ...rule.extensions.map((n) => ({ key: n, text: lists.person(n), without: { extensions: rule.extensions.filter((x) => x !== n) } })),
    ...rule.groups.map((n) => ({
      key: n,
      text: t("destination.groupIs", { target: lists.team(n) }),
      without: { groups: rule.groups.filter((x) => x !== n) },
    })),
  ];
  const option = (x: { value: string; name: string }) => (
    <option key={x.value} value={x.value}>
      {`${x.value} · ${x.name}`}
    </option>
  );
  return (
    <div role="group" aria-labelledby={`${id}-who`} className="space-y-2">
      <p id={`${id}-who`} className="text-sm font-medium">
        {t("callers.allowed")}
      </p>
      {rows.length === 0 ? (
        <p className="text-sm text-muted">{t("callers.nobody")}</p>
      ) : (
        <ul className="space-y-1" data-testid={`${id}-list`}>
          {rows.map((row) => (
            <li key={row.key} className="flex items-center gap-2 text-sm">
              <span className="me-auto min-w-0 wrap-anywhere">
                <bdi>{row.text}</bdi>
              </span>
              <button
                type="button"
                className={btn.small}
                aria-label={t("members.remove", { number: row.key })}
                onClick={() => onChange({ ...rule, ...row.without })}
              >
                {t("common.remove")}
              </button>
            </li>
          ))}
        </ul>
      )}
      {free.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <select
            id={`${id}-add`}
            aria-label={t("callers.addLabel")}
            className={`${inputClass} mt-0 w-auto min-w-0 flex-1`}
            value={chosen}
            onChange={(e) => setPick(e.target.value)}
          >
            {people.length > 0 && <optgroup label={t("nav.extensions")}>{people.map(option)}</optgroup>}
            {teams.length > 0 && <optgroup label={t("nav.ringGroups")}>{teams.map(option)}</optgroup>}
          </select>
          <button
            type="button"
            className={btn.small}
            onClick={() =>
              onChange(
                isTeam
                  ? { ...rule, groups: [...rule.groups, chosen] }
                  : { ...rule, extensions: [...rule.extensions, chosen] },
              )
            }
          >
            {t("members.add")}
          </button>
        </div>
      )}
    </div>
  );
}

/** Whoever answers for this extension usually transfers calls to it too: that needs the right. */
function NotAllowed({ rule, lists, onChange }: { rule: Callers; lists: Lists; onChange: (rule: Callers) => void }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const target = rule.other.type === "extension" ? rule.other.target : null;
  const open = !!target && !rule.extensions.includes(target);
  const seeGroups = can("groups.view");
  const groups = useQuery({
    queryKey: ["ringGroups", "list"],
    queryFn: ringGroupsApi.list,
    enabled: open && rule.groups.length > 0 && seeGroups,
  });
  if (!open) return null;
  // Not known whether one of the groups has it: say nothing.
  if (rule.groups.length > 0 && !groups.data) return null;
  if (groups.data?.some((g) => rule.groups.includes(g.number) && g.members.includes(target))) return null;
  return (
    <div className={`${note.warn} flex flex-wrap items-center gap-2 text-sm`} data-testid="callers-not-allowed">
      <p className="me-auto min-w-0 flex-1">{t("callers.notAllowed", { target: lists.person(target) })}</p>
      <button
        type="button"
        className={btn.small}
        onClick={() => onChange({ ...rule, extensions: [...rule.extensions, target] })}
      >
        {t("callers.allowIt")}
      </button>
    </div>
  );
}

/** Where callers go who may not call; `outside` adds "the same place" (null) and "let through". */
function Place({
  id,
  label,
  number,
  voicemail,
  outside = false,
  value,
  lists,
  onChange,
}: {
  id: string;
  label: string;
  number?: string;
  voicemail: boolean;
  outside?: boolean;
  value: Callers["outside"];
  lists: Lists;
  onChange: (place: Callers["outside"]) => void;
}) {
  const { t } = useTranslation();
  const people = lists.people.filter((p) => p.value !== number);
  const target = (value && "target" in value && value.target) || "";
  const targets = (value?.type === "extension" ? people : lists.sounds).map((x) => ({
    value: x.value,
    text: value?.type === "extension" ? `${x.value} · ${x.name}` : x.name,
  }));
  // A target that is no longer listed still shows, so the select never lies.
  if (target && !targets.some((x) => x.value === target)) {
    targets.push({ value: target, text: value?.type === "extension" ? lists.person(target) : lists.sound(target) });
  }
  function setType(type: string) {
    if (type === SAME) onChange(null);
    else if (type === ALLOW) onChange({ type: ALLOW });
    else if (type === "extension") onChange({ type, target: people[0]?.value ?? "" });
    else onChange({ type: type as "voicemail" | "announcement" });
  }
  const which = value?.type === "extension" ? "destination.which.extension" : "callers.which.announcement";
  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <div className="mt-1 flex flex-wrap gap-2">
        <select
          id={id}
          className={`${inputClass} mt-0 w-auto min-w-0 flex-1`}
          value={value?.type ?? SAME}
          onChange={(e) => setType(e.target.value)}
        >
          {outside && <option value={SAME}>{t("callers.outside.same")}</option>}
          {outside && <option value={ALLOW}>{t("callers.outside.allow")}</option>}
          {PLACES.map((p) => (
            <option key={p} value={p} disabled={p === "voicemail" && !voicemail}>
              {t(p === "voicemail" && !voicemail ? "callers.place.voicemailOff" : `callers.place.${p}`)}
            </option>
          ))}
        </select>
        {(value?.type === "extension" || value?.type === "announcement") && (
          <select
            aria-label={t(which, { label })}
            className={`${inputClass} mt-0 w-auto min-w-0 flex-1`}
            value={target}
            onChange={(e) =>
              onChange(e.target.value ? { type: value.type, target: e.target.value } : { type: value.type })
            }
          >
            {value.type === "announcement" && <option value="">{t("callers.standardMessage")}</option>}
            {value.type === "extension" && !target && (
              <option value="">{t(targets.length ? "destination.needed" : "destination.none.extension")}</option>
            )}
            {targets.map((x) => (
              <option key={x.value} value={x.value}>
                {x.text}
              </option>
            ))}
          </select>
        )}
      </div>
    </div>
  );
}

/** In words, for the page of an extension. */
export function useCallerText() {
  const { t } = useTranslation();
  const lists = useLists();
  const place = (p: NonNullable<Callers["outside"]>) => {
    if (p.type === "allow") return t("callers.outside.allow");
    if (p.type === "extension") return t("destination.extensionIs", { target: lists.person(p.target ?? "") });
    if (p.type === "announcement" && p.target) return t("callers.messageIs", { name: lists.sound(p.target) });
    return t(`callers.place.${p.type}`);
  };
  return (rule: Callers) => ({
    who:
      [
        ...rule.extensions.map(lists.person),
        ...rule.groups.map((g) => t("destination.groupIs", { target: lists.team(g) })),
      ].join(t("members.separator")) || t("callers.nobody"),
    other: place(rule.other),
    outside: rule.outside ? place(rule.outside) : t("callers.outside.same"),
  });
}

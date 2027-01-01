import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { type Extension, extensionsApi } from "../../api/extensions";
import { cleanDest, type Destination, menusApi } from "../../api/ivr";
import {
  GROUP_MAX,
  GROUP_MIN,
  GROUP_STRATEGIES,
  type GroupStrategy,
  nextFree,
  QUEUE_ERRORS,
  type RingGroup,
  ringGroupsApi,
  validateGroup,
} from "../../api/queues";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { DestinationPicker, useDestLabel } from "../../components/DestinationPicker";
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, Ltr, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Beside, fields, FormGroup, FormPanel } from "../../components/FormPanel";
import { MembersEditor } from "../../components/MembersEditor";
import { Spinner } from "../../components/Spinner";
import { type Unsaved, useUnsaved } from "../../components/Unsaved";
import { PageHead } from "../../components/PageHead";

type Open = { kind: "create" } | { kind: "edit"; group: RingGroup } | { kind: "delete"; group: RingGroup } | null;

/** Members as "1001 · Reception, 1002 · Sales". */
export function useMemberText(extensions: Extension[]) {
  const { t } = useTranslation();
  return (members: string[]) =>
    members
      .map((m) => {
        const e = extensions.find((x) => x.number === m);
        return e ? `${m} · ${e.display_name}` : m;
      })
      .join(t("members.separator"));
}

export function RingGroupsPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canManage = can("groups.manage");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const groups = useQuery({ queryKey: ["ringGroups", "list"], queryFn: ringGroupsApi.list });
  const menus = useQuery({ queryKey: ["menus", "list"], queryFn: menusApi.list });
  const extensions = useQuery({ queryKey: ["extensions", "all"], queryFn: extensionsApi.all });
  const lists = { extensions: extensions.data ?? [], menus: menus.data ?? [] };
  const destLabel = useDestLabel(lists);
  const memberText = useMemberText(lists.extensions);
  const close = () => setOpen(null);
  const unsaved = useUnsaved();
  const go = (next: Open) => unsaved.leave(() => setOpen(next));
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["ringGroups"] });

  return (
    <section className="space-y-4">
      <PageHead title={t("groups.title")}>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => go({ kind: "create" })}>
            {t("groups.create")}
          </button>
        )}
      </PageHead>
      <p className="text-sm text-ink2">{t("groups.intro")}</p>
      <Beside
        panel={
          (open?.kind === "create" || open?.kind === "edit") && (
            <GroupForm
              key={open.kind === "edit" ? open.group.number : "new"}
              group={open.kind === "edit" ? open.group : undefined}
              groups={groups.data ?? []}
              {...lists}
              unsaved={unsaved}
              onClose={close}
            />
          )
        }
      >
        {groups.isError && <ErrorAlert error={groups.error} known={QUEUE_ERRORS} />}
        {groups.isPending ? (
          <Spinner />
        ) : groups.data?.length === 0 ? (
          <EmptyNote>{t("groups.empty")}</EmptyNote>
        ) : (
          <div className={tableWrap}>
            <table className="stack w-full text-sm">
              <thead className={theadClass}>
                <tr>
                  <th className="p-3 text-start">{t("groups.field.number")}</th>
                  <th className="p-3 text-start">{t("groups.field.name")}</th>
                  <th className="p-3 text-start">{t("groups.field.members")}</th>
                  <th className="extra p-3 text-start">{t("groups.field.strategy")}</th>
                  <th className="extra p-3 text-start">{t("groups.field.fallback")}</th>
                  {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
                </tr>
              </thead>
              <tbody>
                {groups.data?.map((group) => (
                  <tr key={group.number} className={`${rowClass} ${open?.kind === "edit" && open.group.number === group.number ? "bg-sel text-on-sel" : ""}`} data-testid={`group-${group.number}`}>
                    <td data-label={t("groups.field.number")} className="p-3">
                      <Ltr className="font-semibold">{group.number}</Ltr>
                    </td>
                    <td data-label={t("groups.field.name")} className="p-3">{group.name}</td>
                    <td data-label={t("groups.field.members")} className="p-3">{memberText(group.members)}</td>
                    <td data-label={t("groups.field.strategy")} className="extra p-3">
                      {t(`groups.strategy.${group.strategy}`)}
                      <span className="block text-xs text-muted">
                        {t(group.strategy === "hunt" ? "groups.ringTimeEach" : "groups.ringTimeAll", { n: group.ring_time.toLocaleString(i18n.language) })}
                      </span>
                    </td>
                    <td data-label={t("groups.field.fallback")} className="extra p-3">{destLabel(group.fallback)}</td>
                    {canManage && (
                      <td className="p-3">
                        <div className="flex justify-end gap-2">
                          <button type="button" className={btn.small} onClick={() => go({ kind: "edit", group })}>
                            {t("common.edit")}
                          </button>
                          <button type="button" className={btn.small} onClick={() => go({ kind: "delete", group })}>
                            {t("common.delete")}
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Beside>

      {unsaved.question}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("groups.deleteTitle", { number: open.group.number })}
          message={t("groups.deleteConfirm", { number: open.group.number, name: open.group.name })}
          remove={() => ringGroupsApi.remove(open.group.number)}
          onDone={refresh}
          onClose={close}
          known={QUEUE_ERRORS}
        />
      )}
    </section>
  );
}

function GroupForm({
  group,
  groups,
  extensions,
  menus,
  unsaved,
  onClose,
}: {
  group?: RingGroup;
  groups: RingGroup[];
  extensions: Extension[];
  menus: { number: string; name: string }[];
  unsaved: Unsaved;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!group;
  const [number, setNumber] = useState(
    group?.number ??
      nextFree(
        groups.map((g) => g.number),
        GROUP_MIN,
        GROUP_MAX,
      ),
  );
  const [name, setName] = useState(group?.name ?? "");
  const [members, setMembers] = useState<string[]>(group?.members ?? []);
  const [strategy, setStrategy] = useState<GroupStrategy>(group?.strategy ?? "ringall");
  const [ringTime, setRingTime] = useState(String(group?.ring_time ?? 20));
  const [fallback, setFallback] = useState<Destination>(group?.fallback ?? { type: "hangup" });
  const [touched, setTouched] = useState(false);
  const errors = validateGroup({ number: editing ? undefined : number, name, members, ringTime, fallback });
  const shown = touched ? errors : {};

  const save = useMutation({
    mutationFn: async () => {
      const body = { name: name.trim(), members, strategy, ring_time: Number(ringTime), fallback: cleanDest(fallback) };
      if (group) await ringGroupsApi.update(group.number, body);
      else await ringGroupsApi.create({ ...body, number: number.trim() });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ringGroups"] });
      onClose();
    },
  });

  function onSubmit() {
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  const aria = {
    number: describedBy("group-number", shown.number, true),
    name: describedBy("group-name", shown.name),
    strategy: describedBy("group-strategy", undefined, true),
    ringTime: describedBy("group-ring-time", shown.ringTime, true),
  };
  const ringHelp = t(strategy === "hunt" ? "groups.form.ringTimeHelpEach" : "groups.form.ringTimeHelpAll");

  return (
    <FormPanel
      title={editing ? t("groups.editTitle", { number: group.number }) : t("groups.createTitle")}
      initial={group?.name.trim().charAt(0)}
      values={{ number, name, members, strategy, ringTime, fallback }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={QUEUE_ERRORS} />}
      <div className={fields}>
        {!editing && (
          <Field id="group-number" label={t("groups.field.number")} error={shown.number} help={t("groups.form.numberHelp")}>
            <input
              id="group-number"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              {...aria.number}
            />
          </Field>
        )}
        <Field id="group-name" label={t("groups.field.name")} error={shown.name}>
          <input id="group-name" className={inputClass} value={name} onChange={(e) => setName(e.target.value)} {...aria.name} />
        </Field>
      </div>
      <MembersEditor
        id="group-members"
        label={t("groups.field.members")}
        help={t("groups.form.membersHelp")}
        members={members}
        extensions={extensions}
        onChange={setMembers}
        error={shown.members}
      />
      <FormGroup title={t("queues.group.ring")}>
        <div className={fields}>
          <Field id="group-strategy" label={t("groups.field.strategy")} help={t(`groups.strategyHelp.${strategy}`)}>
            <select
              id="group-strategy"
              className={inputClass}
              value={strategy}
              onChange={(e) => setStrategy(e.target.value as GroupStrategy)}
              {...aria.strategy}
            >
              {GROUP_STRATEGIES.map((s) => (
                <option key={s} value={s}>
                  {t(`groups.strategy.${s}`)}
                </option>
              ))}
            </select>
          </Field>
          <Field id="group-ring-time" label={t("groups.field.ringTime")} error={shown.ringTime} help={ringHelp}>
            <input
              id="group-ring-time"
              className={inputClass}
              dir="ltr"
              inputMode="numeric"
              value={ringTime}
              onChange={(e) => setRingTime(e.target.value)}
              {...aria.ringTime}
            />
          </Field>
        </div>
      </FormGroup>
      <FormGroup title={t("form.nobodyAnswers")}>
        <DestinationPicker
          id="group-fallback"
          label={t("groups.field.fallback")}
          value={fallback}
          onChange={setFallback}
          error={shown.fallback}
          extensions={extensions}
          menus={menus}
          help={t("groups.form.fallbackHelp")}
        />
      </FormGroup>
    </FormPanel>
  );
}

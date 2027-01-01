import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { type Extension, extensionsApi } from "../../api/extensions";
import { cleanDest, type Destination, menusApi } from "../../api/ivr";
import { musicApi } from "../../api/music";
import {
  ANNOUNCE,
  type Announce,
  callQueuesApi,
  nextFree,
  type Queue,
  QUEUE_ERRORS,
  QUEUE_MAX,
  QUEUE_MIN,
  QUEUE_STRATEGIES,
  type QueueStrategy,
  validateQueue,
} from "../../api/queues";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { DestinationPicker, useDestLabel } from "../../components/DestinationPicker";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, Ltr, rowClass, tableWrap, theadClass } from "../../components/Form";
import { MusicOptions } from "../../components/MusicOptions";
import { MembersEditor } from "../../components/MembersEditor";
import { Spinner } from "../../components/Spinner";
import { useMemberText } from "./RingGroupsPage";

type Open = { kind: "create" } | { kind: "edit"; queue: Queue } | { kind: "delete"; queue: Queue } | null;

export function QueuesPage() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canManage = can("queues.manage");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const queues = useQuery({ queryKey: ["queues", "list"], queryFn: callQueuesApi.list });
  const menus = useQuery({ queryKey: ["menus", "list"], queryFn: menusApi.list });
  const extensions = useQuery({ queryKey: ["extensions", "all"], queryFn: extensionsApi.all });
  const lists = { extensions: extensions.data ?? [], menus: menus.data ?? [] };
  const destLabel = useDestLabel(lists);
  const memberText = useMemberText(lists.extensions);
  const close = () => setOpen(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["queues"] });

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="me-auto text-2xl font-bold">{t("queues.title")}</h1>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => setOpen({ kind: "create" })}>
            {t("queues.create")}
          </button>
        )}
      </div>
      <p className="text-sm text-ink2">{t("queues.intro")}</p>
      {queues.isError && <ErrorAlert error={queues.error} known={QUEUE_ERRORS} />}
      {queues.isPending ? (
        <Spinner />
      ) : queues.data?.length === 0 ? (
        <EmptyNote>{t("queues.empty")}</EmptyNote>
      ) : (
        <div className={tableWrap}>
          <table className="stack w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("queues.field.number")}</th>
                <th className="p-3 text-start">{t("queues.field.name")}</th>
                <th className="p-3 text-start">{t("queues.field.members")}</th>
                <th className="p-3 text-start">{t("queues.field.strategy")}</th>
                <th className="p-3 text-start">{t("queues.field.maxWait")}</th>
                <th className="p-3 text-start">{t("queues.field.fallback")}</th>
                {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
              </tr>
            </thead>
            <tbody>
              {queues.data?.map((queue) => (
                <tr key={queue.number} className={rowClass} data-testid={`queue-${queue.number}`}>
                  <td data-label={t("queues.field.number")} className="p-3">
                    <Ltr className="font-semibold">{queue.number}</Ltr>
                  </td>
                  <td data-label={t("queues.field.name")} className="p-3">{queue.name}</td>
                  <td data-label={t("queues.field.members")} className="p-3">{memberText(queue.members)}</td>
                  <td data-label={t("queues.field.strategy")} className="p-3">{t(`queues.strategy.${queue.strategy}`)}</td>
                  <td data-label={t("queues.field.maxWait")} className="p-3">{t("queues.seconds", { n: queue.max_wait.toLocaleString(i18n.language) })}</td>
                  <td data-label={t("queues.field.fallback")} className="p-3">{destLabel(queue.fallback)}</td>
                  {canManage && (
                    <td className="p-3">
                      <div className="flex justify-end gap-2">
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "edit", queue })}>
                          {t("common.edit")}
                        </button>
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "delete", queue })}>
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

      {(open?.kind === "create" || open?.kind === "edit") && (
        <QueueDialog
          queue={open.kind === "edit" ? open.queue : undefined}
          queues={queues.data ?? []}
          {...lists}
          onClose={close}
        />
      )}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("queues.deleteTitle", { number: open.queue.number })}
          message={t("queues.deleteConfirm", { number: open.queue.number, name: open.queue.name })}
          remove={() => callQueuesApi.remove(open.queue.number)}
          onDone={refresh}
          onClose={close}
          known={QUEUE_ERRORS}
        />
      )}
    </section>
  );
}

function NumberField({
  id,
  label,
  help,
  error,
  value,
  onChange,
}: {
  id: string;
  label: string;
  help: string;
  error?: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const aria = describedBy(id, error, true);
  return (
    <Field id={id} label={label} error={error} help={help}>
      <input
        id={id}
        className={inputClass}
        dir="ltr"
        inputMode="numeric"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        {...aria}
      />
    </Field>
  );
}

function QueueDialog({
  queue,
  queues,
  extensions,
  menus,
  onClose,
}: {
  queue?: Queue;
  queues: Queue[];
  extensions: Extension[];
  menus: { number: string; name: string }[];
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editing = !!queue;
  const [number, setNumber] = useState(
    queue?.number ??
      nextFree(
        queues.map((q) => q.number),
        QUEUE_MIN,
        QUEUE_MAX,
      ),
  );
  const [name, setName] = useState(queue?.name ?? "");
  const [members, setMembers] = useState<string[]>(queue?.members ?? []);
  const [strategy, setStrategy] = useState<QueueStrategy>(queue?.strategy ?? "ringall");
  const [ringTime, setRingTime] = useState(String(queue?.ring_time ?? 20));
  const [maxWait, setMaxWait] = useState(String(queue?.max_wait ?? 300));
  const [maxCallers, setMaxCallers] = useState(String(queue?.max_callers ?? 0));
  const [wrapupTime, setWrapupTime] = useState(String(queue?.wrapup_time ?? 0));
  const [music, setMusic] = useState(queue?.music ?? true);
  const [musicId, setMusicId] = useState<number | null | undefined>(queue?.music_id);
  const library = useQuery({ queryKey: ["music"], queryFn: musicApi.list });
  // A new queue begins with the music of the installation, until another one is chosen.
  const chosenMusic = musicId === undefined ? (library.data?.new_queue_music_id ?? null) : musicId;
  const [announce, setAnnounce] = useState<Announce>(queue?.announce ?? "off");
  const [fallback, setFallback] = useState<Destination>(queue?.fallback ?? { type: "hangup" });
  const [touched, setTouched] = useState(false);
  const errors = validateQueue({
    number: editing ? undefined : number,
    name,
    members,
    ringTime,
    maxWait,
    maxCallers,
    wrapupTime,
    fallback,
  });
  const shown = touched ? errors : {};

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: name.trim(),
        members,
        strategy,
        ring_time: Number(ringTime),
        max_wait: Number(maxWait),
        max_callers: Number(maxCallers),
        wrapup_time: Number(wrapupTime),
        music,
        // Not sent while it is not known: the server then takes the music of the installation.
        music_id: musicId === undefined && !library.data ? undefined : chosenMusic,
        announce,
        fallback: cleanDest(fallback),
      };
      if (queue) await callQueuesApi.update(queue.number, body);
      else await callQueuesApi.create({ ...body, number: number.trim() });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["queues"] });
      void queryClient.invalidateQueries({ queryKey: ["music"] });
      onClose();
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  const aria = {
    name: describedBy("queue-name", shown.name),
    strategy: describedBy("queue-strategy", undefined, true),
  };

  return (
    <Dialog title={editing ? t("queues.editTitle", { number: queue.number }) : t("queues.createTitle")} onClose={onClose} wide>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && <ErrorAlert error={save.error} known={QUEUE_ERRORS} />}
        <div className="grid gap-4 sm:grid-cols-2">
          {!editing && (
            <NumberField
              id="queue-number"
              label={t("queues.field.number")}
              help={t("queues.form.numberHelp")}
              error={shown.number}
              value={number}
              onChange={setNumber}
            />
          )}
          <Field id="queue-name" label={t("queues.field.name")} error={shown.name}>
            <input id="queue-name" className={inputClass} value={name} onChange={(e) => setName(e.target.value)} {...aria.name} />
          </Field>
        </div>
        <MembersEditor
          id="queue-members"
          label={t("queues.field.members")}
          help={t("queues.form.membersHelp")}
          members={members}
          extensions={extensions}
          onChange={setMembers}
          error={shown.members}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="queue-strategy" label={t("queues.field.strategy")} help={t(`queues.strategyHelp.${strategy}`)}>
            <select
              id="queue-strategy"
              className={inputClass}
              value={strategy}
              onChange={(e) => setStrategy(e.target.value as QueueStrategy)}
              {...aria.strategy}
            >
              {QUEUE_STRATEGIES.map((s) => (
                <option key={s} value={s}>
                  {t(`queues.strategy.${s}`)}
                </option>
              ))}
            </select>
          </Field>
          <NumberField
            id="queue-ring-time"
            label={t("queues.field.ringTime")}
            help={t("queues.form.ringTimeHelp")}
            error={shown.ringTime}
            value={ringTime}
            onChange={setRingTime}
          />
          <NumberField
            id="queue-max-wait"
            label={t("queues.field.maxWait")}
            help={t("queues.form.maxWaitHelp")}
            error={shown.maxWait}
            value={maxWait}
            onChange={setMaxWait}
          />
          <NumberField
            id="queue-max-callers"
            label={t("queues.field.maxCallers")}
            help={t("queues.form.maxCallersHelp")}
            error={shown.maxCallers}
            value={maxCallers}
            onChange={setMaxCallers}
          />
          <NumberField
            id="queue-wrapup"
            label={t("queues.field.wrapupTime")}
            help={t("queues.form.wrapupHelp")}
            error={shown.wrapupTime}
            value={wrapupTime}
            onChange={setWrapupTime}
          />
        </div>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={music} onChange={(e) => setMusic(e.target.checked)} />
          <span>{t("queues.field.music")}</span>
        </label>
        {music && (
          <Field id="queue-music" label={t("queues.field.whichMusic")} help={t("queues.form.whichMusicHelp")}>
            <select
              id="queue-music"
              className={inputClass}
              value={chosenMusic ?? ""}
              onChange={(e) => setMusicId(e.target.value ? Number(e.target.value) : null)}
              aria-describedby="queue-music-help"
            >
              <MusicOptions library={library.data} chosen={chosenMusic} />
            </select>
          </Field>
        )}
        <Field
          id="queue-announce"
          label={t("queues.field.announcePosition")}
          help={t(`queues.announceHelp.${announce}`)}
        >
          <select
            id="queue-announce"
            className={inputClass}
            value={announce}
            onChange={(e) => setAnnounce(e.target.value as Announce)}
            aria-describedby="queue-announce-help"
          >
            {ANNOUNCE.map((a) => (
              <option key={a} value={a}>
                {t(`queues.announce.${a}`)}
              </option>
            ))}
          </select>
        </Field>
        <DestinationPicker
          id="queue-fallback"
          label={t("queues.field.fallback")}
          value={fallback}
          onChange={setFallback}
          error={shown.fallback}
          extensions={extensions}
          menus={menus}
        />
        <p className="text-sm text-muted">{t("queues.form.fallbackHelp")}</p>

        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={save.isPending} className={btn.primary}>
            {save.isPending ? t("common.saving") : t("common.save")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

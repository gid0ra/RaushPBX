import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { type Extension, extensionsApi } from "../../api/extensions";
import { cleanDest, type Destination, menusApi } from "../../api/ivr";
import { musicApi } from "../../api/music";
import { callSettingsApi } from "../../api/trunks";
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
import { btn, inputClass } from "../../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, Ltr, rowClass, tableWrap, theadClass } from "../../components/Form";
import { Beside, fields, FormGroup, FormPanel, Switch } from "../../components/FormPanel";
import { MusicOptions } from "../../components/MusicOptions";
import { MembersEditor } from "../../components/MembersEditor";
import { Spinner } from "../../components/Spinner";
import { RecordingRule } from "../../components/RecordingRule";
import { type Unsaved, useUnsaved } from "../../components/Unsaved";
import { useMemberText } from "./RingGroupsPage";
import { PageHead } from "../../components/PageHead";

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
  const unsaved = useUnsaved();
  const go = (next: Open) => unsaved.leave(() => setOpen(next));
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["queues"] });

  return (
    <section className="space-y-4">
      <PageHead title={t("queues.title")}>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => go({ kind: "create" })}>
            {t("queues.create")}
          </button>
        )}
      </PageHead>
      <p className="text-sm text-ink2">{t("queues.intro")}</p>
      <Beside
        panel={
          (open?.kind === "create" || open?.kind === "edit") && (
            <QueueForm
              key={open.kind === "edit" ? open.queue.number : "new"}
              queue={open.kind === "edit" ? open.queue : undefined}
              queues={queues.data ?? []}
              {...lists}
              unsaved={unsaved}
              onClose={close}
            />
          )
        }
      >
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
                  <th className="extra p-3 text-start">{t("queues.field.strategy")}</th>
                  <th className="extra p-3 text-start">{t("queues.field.maxWait")}</th>
                  <th className="extra p-3 text-start">{t("queues.field.fallback")}</th>
                  {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
                </tr>
              </thead>
              <tbody>
                {queues.data?.map((queue) => (
                  <tr key={queue.number} className={`${rowClass} ${open?.kind === "edit" && open.queue.number === queue.number ? "bg-sel text-on-sel" : ""}`} data-testid={`queue-${queue.number}`}>
                    <td data-label={t("queues.field.number")} className="p-3">
                      <Ltr className="font-semibold">{queue.number}</Ltr>
                    </td>
                    <td data-label={t("queues.field.name")} className="p-3">{queue.name}</td>
                    <td data-label={t("queues.field.members")} className="p-3">{memberText(queue.members)}</td>
                    <td data-label={t("queues.field.strategy")} className="extra p-3">{t(`queues.strategy.${queue.strategy}`)}</td>
                    <td data-label={t("queues.field.maxWait")} className="extra p-3">{t("queues.seconds", { n: queue.max_wait.toLocaleString(i18n.language) })}</td>
                    <td data-label={t("queues.field.fallback")} className="extra p-3">{destLabel(queue.fallback)}</td>
                    {canManage && (
                      <td className="p-3">
                        <div className="flex justify-end gap-2">
                          <button type="button" className={btn.small} onClick={() => go({ kind: "edit", queue })}>
                            {t("common.edit")}
                          </button>
                          <button type="button" className={btn.small} onClick={() => go({ kind: "delete", queue })}>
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

function QueueForm({
  queue,
  queues,
  extensions,
  menus,
  unsaved,
  onClose,
}: {
  queue?: Queue;
  queues: Queue[];
  extensions: Extension[];
  menus: { number: string; name: string }[];
  unsaved: Unsaved;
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
  const [recording, setRecording] = useState(queue?.recording ?? "default");
  const [survey, setSurvey] = useState(queue?.survey ?? false);
  const settings = useQuery({ queryKey: ["routes", "settings"], queryFn: callSettingsApi.get }).data;
  const noVoice = (settings?.survey_missing ?? []).length > 0;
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
        recording,
        survey,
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

  function onSubmit() {
    setTouched(true);
    if (Object.keys(errors).length === 0) save.mutate();
  }

  const aria = {
    name: describedBy("queue-name", shown.name),
    strategy: describedBy("queue-strategy", undefined, true),
  };

  return (
    <FormPanel
      title={editing ? t("queues.editTitle", { number: queue.number }) : t("queues.createTitle")}
      initial={queue?.name.trim().charAt(0)}
      values={{ number, name, members, strategy, ringTime, maxWait, maxCallers, wrapupTime, music, musicId, announce, recording, survey, fallback }}
      unsaved={unsaved}
      saving={save.isPending}
      onSubmit={onSubmit}
      onClose={onClose}
    >
      {save.isError && <ErrorAlert error={save.error} known={QUEUE_ERRORS} />}
      <div className={fields}>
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
      <FormGroup title={t("queues.group.ring")}>
        <div className={fields}>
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
            id="queue-wrapup"
            label={t("queues.field.wrapupTime")}
            help={t("queues.form.wrapupHelp")}
            error={shown.wrapupTime}
            value={wrapupTime}
            onChange={setWrapupTime}
          />
        </div>
      </FormGroup>
      <FormGroup title={t("queues.group.wait")}>
        <div className={fields}>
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
        </div>
        <Switch id="queue-music-on" label={t("queues.field.music")} checked={music} onChange={setMusic} />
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
      </FormGroup>
      <FormGroup title={t("recordings.one")}>
        <RecordingRule id="queue-recording" value={recording} onChange={setRecording} />
      </FormGroup>
      <FormGroup title={t("queues.group.after")}>
        <div>
          <Switch
            id="queue-survey"
            label={t("queues.field.survey")}
            help={t("queues.form.surveyHelp")}
            checked={survey}
            disabled={noVoice && !survey}
            onChange={setSurvey}
          />
          {noVoice ? (
            <p role="status" className="mt-1 text-sm text-warn">
              {t("queues.form.surveyNoVoice")}{" "}
              <Link to="/system/prompts" className="underline">
                {t("routes.settings.messagesFix")}
              </Link>
            </p>
          ) : (
            survey &&
            settings?.survey === false && (
              <p role="status" className="mt-1 text-sm text-warn">
                {t("queues.form.surveyOff")}{" "}
                <Link to="/routes" className="underline">
                  {t("queues.form.surveyOffLink")}
                </Link>
              </p>
            )
          )}
        </div>
      </FormGroup>
      <FormGroup title={t("form.nobodyAnswers")}>
        <DestinationPicker
          id="queue-fallback"
          label={t("queues.field.fallback")}
          value={fallback}
          onChange={setFallback}
          error={shown.fallback}
          extensions={extensions}
          menus={menus}
          help={t("queues.form.fallbackHelp")}
        />
      </FormGroup>
    </FormPanel>
  );
}

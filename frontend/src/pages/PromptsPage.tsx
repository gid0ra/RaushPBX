import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { formatDuration, MAX_UPLOAD_BYTES } from "../api/ivr";
import {
  type PendingSound,
  type Prompt,
  PROMPT_FILE_ERRORS,
  type PromptArea,
  promptFilesApi,
  type SoundReport,
} from "../api/promptFiles";
import { type Prompts, PROMPTS_KEY, promptsApi } from "../api/prompts";
import { OWN_VOICE_ERRORS, ownVoicesApi } from "../api/ownVoices";
import { ConfirmDelete } from "../components/ConfirmDelete";
import { btn, Dialog, inputClass } from "../components/Dialog";
import { LANGUAGES } from "../i18n";
import { describedBy, EmptyNote, ErrorAlert, Field, note, rowClass, tableWrap, theadClass } from "../components/Form";
import { Spinner } from "../components/Spinner";
import { AddVoiceDialog, ZipDialog } from "./OwnVoices";

const AREAS: PromptArea[] = ["calls", "test", "queue", "voicemail", "numbers", "dates", "survey"];
const SHOW = ["all", "replaced", "missing"] as const;
type Show = (typeof SHOW)[number];

/** Admin: every sound the system itself plays, with its words; listen, replace one, go back. */
export function PromptsPage() {
  const { t } = useTranslation();
  const voices = useQuery({ queryKey: PROMPTS_KEY, queryFn: promptsApi.get });
  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-bold">{t("promptList.title")}</h1>
      <p className="text-sm text-ink2">{t("promptList.intro")}</p>
      {voices.isError && <ErrorAlert error={voices.error} known={PROMPT_FILE_ERRORS} />}
      {voices.isPending ? <Spinner /> : voices.data && <PromptList current={voices.data} />}
    </section>
  );
}

function PromptList({ current }: { current: Prompts }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [voice, setVoice] = useState(current.voice);
  const [area, setArea] = useState<PromptArea | "">("");
  const [show, setShow] = useState<Show>("all");
  const [search, setSearch] = useState("");
  const [replacing, setReplacing] = useState<Prompt | null>(null);
  const [dialog, setDialog] = useState<"add" | "zip" | "delete" | null>(null);
  const key = ["promptFiles", voice];
  const list = useQuery({ queryKey: key, queryFn: () => promptFilesApi.list(voice) });
  const change = useMutation({
    mutationFn: ({ no, to }: { no: number; to: "previous" | "toDefault" }) => promptFilesApi[to](voice, no),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: key }),
  });
  const player = usePlayer();
  const languageName = new Intl.DisplayNames([i18n.language], { type: "language" });
  const data = list.data;
  const chosen = current.voices.find((v) => v.id === voice);
  const chosenName = chosen?.names[i18n.language] ?? chosen?.names.en ?? "";
  const origin = [chosen?.source, chosen?.license].filter(Boolean).join(" · ");
  const languages = [...new Set([...LANGUAGES.map((l) => l.code), ...current.voices.map((v) => v.language)])];
  const reload = () => queryClient.invalidateQueries({ queryKey: PROMPTS_KEY });
  const missing = data?.prompts.filter((p) => p.state === "missing").length ?? 0;
  const wanted = search.trim().toLowerCase();
  const shown = data?.prompts.filter(
    (p) =>
      (!area || p.area === area) &&
      (show === "all" || (show === "missing" ? p.state === "missing" : p.state === "replaced" || p.state === "waiting")) &&
      (!wanted || p.name.toLowerCase().includes(wanted) || p.text.toLowerCase().includes(wanted) || String(p.no) === wanted),
  );
  const waiting = data?.prompts.some((p) => p.state === "waiting");

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field id="prompt-voice" label={t("promptList.voice")}>
          <select id="prompt-voice" className={inputClass} value={voice} onChange={(e) => setVoice(e.target.value)}>
            {current.voices.map((v) => (
              <option key={v.id} value={v.id}>
                {t("promptList.voiceOption", {
                  language: languageName.of(v.language) ?? v.language,
                  voice: v.names[i18n.language] ?? v.names.en,
                })}
              </option>
            ))}
          </select>
        </Field>
        <Field id="prompt-area" label={t("promptList.area")}>
          <select
            id="prompt-area"
            className={inputClass}
            value={area}
            onChange={(e) => setArea(e.target.value as PromptArea | "")}
          >
            <option value="">{t("promptList.allAreas")}</option>
            {AREAS.filter((a) => data?.prompts.some((p) => p.area === a)).map((a) => (
              <option key={a} value={a}>
                {t(`promptList.areas.${a}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="prompt-show" label={t("promptList.show")}>
          <select id="prompt-show" className={inputClass} value={show} onChange={(e) => setShow(e.target.value as Show)}>
            {SHOW.map((s) => (
              <option key={s} value={s}>
                {t(`promptList.shows.${s}`, { count: missing })}
              </option>
            ))}
          </select>
        </Field>
        <Field id="prompt-search" label={t("promptList.search")}>
          <input
            id="prompt-search"
            type="search"
            className={inputClass}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={btn.secondary} onClick={() => setDialog("add")}>
          {t("ownVoice.add")}
        </button>
        {chosen?.own && (
          <>
            <button type="button" className={btn.secondary} onClick={() => setDialog("zip")}>
              {t("voiceZip.title")}
            </button>
            <button type="button" className={btn.secondary} onClick={() => setDialog("delete")}>
              {t("ownVoice.delete")}
            </button>
          </>
        )}
      </div>
      {chosen?.computer && <p className="text-sm text-ink2">{t("promptList.computer")}</p>}
      {origin && (
        <p dir="auto" className="text-sm text-ink2">
          {origin}
        </p>
      )}
      {data && <p className="text-sm text-ink2">{t("promptList.percent", { percent: data.percent })}</p>}
      {waiting && data && (
        <p className={note.info}>{t("promptList.waitingNote", { count: data.pieces_missing, all: data.pieces })}</p>
      )}
      {list.isError && <ErrorAlert error={list.error} known={PROMPT_FILE_ERRORS} />}
      {change.isError && <ErrorAlert error={change.error} known={PROMPT_FILE_ERRORS} />}
      {player.failed && (
        <p role="alert" className={note.bad}>
          {t("prompts.sampleFailed")}
        </p>
      )}
      {list.isPending ? (
        <Spinner />
      ) : shown?.length === 0 ? (
        <EmptyNote>{t("promptList.empty")}</EmptyNote>
      ) : (
        <div className={tableWrap}>
          <table className="stack w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("promptList.no")}</th>
                <th className="p-3 text-start">{t("promptList.text")}</th>
                <th className="p-3 text-start">{t("promptList.area")}</th>
                <th className="p-3 text-start">{t("promptList.state")}</th>
                <th className="p-3 text-end">{t("extensions.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {shown?.map((p) => {
                const url = promptFilesApi.audioUrl(voice, p.no);
                const playing = player.playing === url;
                return (
                  <tr key={p.no} className={rowClass} data-testid={`prompt-${p.no}`}>
                    <td data-label={t("promptList.no")} className="p-3">{p.no}</td>
                    <td data-label={t("promptList.text")} className="p-3">
                      <span lang={data?.language} dir="auto" className="block">
                        {p.text}
                      </span>
                      <bdi dir="ltr" className="text-xs text-muted">{p.name}</bdi>
                    </td>
                    <td data-label={t("promptList.area")} className="p-3">{t(`promptList.areas.${p.area}`)}</td>
                    <td data-label={t("promptList.state")} className="p-3">
                      {t(`promptList.states.${chosen?.own && p.state === "missing" ? "otherVoice" : p.state}`)}
                    </td>
                    <td className="p-3">
                      <div className="flex flex-wrap justify-end gap-2">
                        {p.has_audio && (
                          <button
                            type="button"
                            className={btn.small}
                            aria-label={t(playing ? "promptList.stopLabel" : "promptList.playLabel", { text: p.text })}
                            onClick={() => player.toggle(url)}
                          >
                            {t(playing ? "prompts.stop" : "prompts.play")}
                          </button>
                        )}
                        <button
                          type="button"
                          className={btn.small}
                          aria-label={t("promptList.replaceLabel", { text: p.text })}
                          onClick={() => {
                            player.stop();
                            setReplacing(p);
                          }}
                        >
                          {t("promptList.replace")}
                        </button>
                        {p.can_go_back && (
                          <button
                            type="button"
                            className={btn.small}
                            disabled={change.isPending}
                            onClick={() => change.mutate({ no: p.no, to: "previous" })}
                          >
                            {t("promptList.previous")}
                          </button>
                        )}
                        {(p.state === "replaced" || p.state === "waiting") && (
                          <button
                            type="button"
                            className={btn.small}
                            disabled={change.isPending}
                            onClick={() => change.mutate({ no: p.no, to: "toDefault" })}
                          >
                            {t("promptList.toDefault")}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <audio {...player.props} />
      {dialog === "add" && (
        <AddVoiceDialog
          languages={languages}
          onAdded={(id) => {
            void reload().then(() => {
              setVoice(id);
              setDialog(null);
            });
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "zip" && (
        <ZipDialog
          voice={voice}
          language={chosen?.language ?? ""}
          onDone={() => void queryClient.invalidateQueries({ queryKey: key })}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "delete" && (
        <ConfirmDelete
          title={t("ownVoice.delete")}
          message={t("ownVoice.deleteMessage", { name: chosenName })}
          remove={() => ownVoicesApi.remove(voice)}
          onDone={() => {
            setVoice(current.voice);
            void reload();
          }}
          onClose={() => setDialog(null)}
          known={OWN_VOICE_ERRORS}
        />
      )}
      {replacing && (
        <ReplaceDialog
          voice={voice}
          language={data?.language}
          prompt={replacing}
          onDone={() => void queryClient.invalidateQueries({ queryKey: key })}
          onClose={() => setReplacing(null)}
        />
      )}
    </>
  );
}

/** One player for the whole list: starting a sound stops the other. */
function usePlayer() {
  const ref = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const audio = ref.current;
    return () => audio?.pause();
  }, []);

  function stop() {
    ref.current?.pause();
    setPlaying(null);
  }

  function toggle(url: string) {
    const audio = ref.current;
    if (!audio) return;
    setFailed(false);
    if (playing === url) {
      stop();
      return;
    }
    audio.src = url;
    setPlaying(url);
    audio.play().catch((error: unknown) => {
      // Another sound was started meanwhile: not a failure of this one.
      if (error instanceof DOMException && error.name === "AbortError") return;
      setPlaying(null);
      setFailed(true);
    });
  }

  return { playing, failed, stop, toggle, props: { ref, onEnded: () => setPlaying(null) } };
}

/** Choose a file, hear it as it came and prepared, then use one of the two. */
function ReplaceDialog({
  voice,
  language,
  prompt,
  onDone,
  onClose,
}: {
  voice: string;
  language?: string;
  prompt: Prompt;
  onDone: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [touched, setTouched] = useState(false);
  const [prepared, setPrepared] = useState(true);
  const fileError = !file ? "sounds.form.fileNeeded" : file.size > MAX_UPLOAD_BYTES ? "sounds.form.tooLarge" : undefined;
  const upload = useMutation({ mutationFn: () => promptFilesApi.upload(voice, prompt.no, file as File) });
  const pending = upload.data;
  const urls = pending && {
    before: promptFilesApi.pendingUrl(pending.token, "before"),
    after: promptFilesApi.pendingUrl(pending.token, "after"),
  };
  const use = useMutation({
    mutationFn: (sound: PendingSound) => promptFilesApi.use(sound.token, prepared),
    onSuccess: () => {
      onDone();
      onClose();
    },
  });

  function close() {
    // Not used: the server need not keep it. It removes it later anyway.
    if (pending) void promptFilesApi.cancel(pending.token).catch(() => undefined);
    onClose();
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (pending) {
      use.mutate(pending);
      return;
    }
    setTouched(true);
    if (!fileError) upload.mutate();
  }

  const shownError = touched ? fileError : undefined;
  const aria = describedBy("prompt-file", shownError, true);
  return (
    <Dialog title={t("promptList.replaceTitle", { no: prompt.no })} onClose={close}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <div className={note.info}>
          <p lang={language} dir="auto" className="text-lg">
            {prompt.text}
          </p>
          <p className="text-sm">{t(`promptList.tones.${prompt.tone}`)}</p>
        </div>
        {prompt.piece && <p className="text-sm">{t("promptList.pieceHelp")}</p>}
        {upload.isError && <ErrorAlert error={upload.error} known={PROMPT_FILE_ERRORS} />}
        {use.isError && <ErrorAlert error={use.error} known={PROMPT_FILE_ERRORS} />}
        {pending && urls ? (
          <fieldset className="space-y-3">
            <legend className="font-medium">{t("promptList.choose")}</legend>
            <Version
              label={t("promptList.prepared")}
              help={t("promptList.preparedHelp")}
              url={urls.after}
              report={pending.after}
              checked={prepared}
              onChoose={() => setPrepared(true)}
            />
            <Version
              label={t("promptList.asUploaded")}
              url={urls.before}
              report={pending.before}
              checked={!prepared}
              onChoose={() => setPrepared(false)}
            />
            {pending.before.problems.length > 0 && (
              <div className={note.warn}>
                <p>{t("promptList.problemsTitle")}</p>
                <ul className="list-disc ps-5">
                  {pending.before.problems.map((p) => (
                    <li key={p}>{t(`promptList.problems.${p}`)}</li>
                  ))}
                </ul>
              </div>
            )}
          </fieldset>
        ) : (
          <Field id="prompt-file" label={t("sounds.field.file")} error={shownError} help={t("promptList.fileHelp")}>
            <input
              id="prompt-file"
              type="file"
              accept="audio/*,.wav,.mp3,.ogg,.oga,.opus,.m4a,.flac,.ulaw,.alaw,.gsm,.g722"
              className={inputClass}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              {...aria}
            />
          </Field>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={close} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={upload.isPending || use.isPending} className={btn.primary}>
            {pending ? t("promptList.use") : upload.isPending ? t("sounds.uploading") : t("promptList.check")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Version({
  label,
  help,
  url,
  report,
  checked,
  onChoose,
}: {
  label: string;
  help?: string;
  url: string;
  report: SoundReport;
  checked: boolean;
  onChoose: () => void;
}) {
  return (
    <div className="space-y-1">
      <label className="flex min-h-11 items-center gap-2">
        <input type="radio" name="prompt-version" checked={checked} onChange={onChoose} />
        {label}
        <span className="text-sm text-muted">{formatDuration(report.duration_ms)}</span>
      </label>
      {help && <p className="text-sm text-muted">{help}</p>}
      <audio controls preload="none" src={url} aria-label={label} className="h-10 w-full" />
    </div>
  );
}

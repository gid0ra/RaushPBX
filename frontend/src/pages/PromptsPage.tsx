import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type Prompt,
  PROMPT_FILE_ERRORS,
  type PromptArea,
  promptFilesApi,
} from "../api/promptFiles";
import { type Prompts, PROMPTS_KEY, promptsApi } from "../api/prompts";
import { OWN_VOICE_ERRORS, ownVoicesApi } from "../api/ownVoices";
import { DownloadButton } from "../components/Calculating";
import { ConfirmDelete } from "../components/ConfirmDelete";
import { btn, inputClass } from "../components/Dialog";
import { LANGUAGES } from "../i18n";
import { EmptyNote, ErrorAlert, Field, note, rowClass, tableWrap, theadClass } from "../components/Form";
import { Spinner } from "../components/Spinner";
import { AddVoiceDialog, ZipDialog } from "./OwnVoices";
import { ReplaceDialog } from "./ReplacePrompt";
import { PageHead } from "../components/PageHead";

const AREAS: PromptArea[] = ["calls", "test", "queue", "voicemail", "numbers", "dates", "survey"];
const SHOW = ["all", "replaced", "missing"] as const;
type Show = (typeof SHOW)[number];

/** Admin: every sound the system itself plays, with its words; listen, replace one, go back. */
export function PromptsPage() {
  const { t } = useTranslation();
  const voices = useQuery({ queryKey: PROMPTS_KEY, queryFn: promptsApi.get });
  return (
    <section className="space-y-4">
      <PageHead title={t("promptList.title")} />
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
  const sheetUrl = promptFilesApi.sheetUrl(voice, i18n.language, show === "missing");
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
      {data && <DownloadButton url={sheetUrl} name={`recording-sheet-${data.language}.xlsx`} label={t("promptList.sheet")} />}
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

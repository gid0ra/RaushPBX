import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { extensionsApi } from "../api/extensions";
import { formatDuration, MAX_UPLOAD_BYTES } from "../api/ivr";
import { type PendingSound, type Prompt, PROMPT_FILE_ERRORS, promptFilesApi, type SoundReport } from "../api/promptFiles";
import { btn, Dialog, inputClass } from "../components/Dialog";
import { describedBy, EmptyNote, ErrorAlert, Field, note } from "../components/Form";
import { formatTime } from "../format";
import { micAvailable, type MicProblem, micProblem, record, type Recorder } from "../recorder";

const SOURCES = ["file", "microphone", "phone"] as const;
const MAX_SECONDS = 60;
const POLL_MS = 2000;

/** A new sound from a file, the microphone or a phone: hear it as it came and prepared, then use
 *  one of the two. */
export function ReplaceDialog({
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
  const [source, setSource] = useState<(typeof SOURCES)[number]>("file");
  const [pending, setPending] = useState<PendingSound | null>(null);
  const [prepared, setPrepared] = useState(true);
  // What the server keeps for this dialog: a sound, or the place for one from a phone.
  const token = useRef<string | null>(null);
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

  function forget() {
    // Not used: the server need not keep it. It removes it later anyway.
    if (token.current) void promptFilesApi.cancel(token.current).catch(() => undefined);
    token.current = null;
  }

  function close() {
    forget();
    onClose();
  }

  function arrived(sound: PendingSound) {
    token.current = sound.token;
    setPending(sound);
  }

  return (
    <Dialog title={t("promptList.replaceTitle", { no: prompt.no })} onClose={close}>
      <div className="space-y-4">
        <div className={note.info}>
          <p lang={language} dir="auto" className="text-lg">
            {prompt.text}
          </p>
          <p className="text-sm">{t(`promptList.tones.${prompt.tone}`)}</p>
        </div>
        {prompt.piece && <p className="text-sm">{t("promptList.pieceHelp")}</p>}
        {!pending && (
          <fieldset>
            <legend className="text-sm font-medium">{t("promptList.source.label")}</legend>
            {SOURCES.map((s) => (
              <label key={s} className="flex min-h-11 items-center gap-2">
                <input
                  type="radio"
                  name="prompt-source"
                  checked={source === s}
                  onChange={() => {
                    forget();
                    setSource(s);
                  }}
                />
                {t(`promptList.source.${s}`)}
              </label>
            ))}
          </fieldset>
        )}
        {!pending && source === "file" && <FromFile voice={voice} no={prompt.no} onSound={arrived} onCancel={close} />}
        {!pending && source === "microphone" && (
          <FromMicrophone voice={voice} no={prompt.no} onSound={arrived} onCancel={close} />
        )}
        {!pending && source === "phone" && (
          <FromPhone
            voice={voice}
            no={prompt.no}
            onArmed={(t) => {
              token.current = t;
            }}
            onSound={arrived}
            onCancel={close}
          />
        )}
        {pending && urls && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              use.mutate(pending);
            }}
            className="space-y-4"
          >
            {use.isError && <ErrorAlert error={use.error} known={PROMPT_FILE_ERRORS} />}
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
            <Buttons label={t("promptList.use")} busy={use.isPending} onCancel={close} />
          </form>
        )}
      </div>
    </Dialog>
  );
}

type SourceProps = {
  voice: string;
  no: number;
  onSound: (sound: PendingSound) => void;
  onCancel: () => void;
};

function Buttons({ label, busy, onCancel }: { label?: string; busy?: boolean; onCancel: () => void }) {
  const { t } = useTranslation();
  return (
    <div className="flex justify-end gap-2 pt-2">
      <button type="button" onClick={onCancel} className={btn.secondary}>
        {t("common.cancel")}
      </button>
      {label && (
        <button type="submit" disabled={busy} className={btn.primary}>
          {label}
        </button>
      )}
    </div>
  );
}

function FromFile({ voice, no, onSound, onCancel }: SourceProps) {
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [touched, setTouched] = useState(false);
  const fileError = !file ? "sounds.form.fileNeeded" : file.size > MAX_UPLOAD_BYTES ? "sounds.form.tooLarge" : undefined;
  const upload = useMutation({
    mutationFn: () => promptFilesApi.upload(voice, no, file as File),
    onSuccess: onSound,
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!fileError) upload.mutate();
  }

  const shownError = touched ? fileError : undefined;
  const aria = describedBy("prompt-file", shownError, true);
  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {upload.isError && <ErrorAlert error={upload.error} known={PROMPT_FILE_ERRORS} />}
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
      <Buttons
        label={upload.isPending ? t("sounds.uploading") : t("promptList.check")}
        busy={upload.isPending}
        onCancel={onCancel}
      />
    </form>
  );
}

function FromMicrophone({ voice, no, onSound, onCancel }: SourceProps) {
  const { t } = useTranslation();
  const [problem, setProblem] = useState<MicProblem | null>(micAvailable() ? null : "insecure");
  const [seconds, setSeconds] = useState<number | null>(null);
  const [starting, setStarting] = useState(false);
  const recorder = useRef<Recorder | null>(null);
  const gone = useRef(false);
  const upload = useMutation({
    mutationFn: (file: File) => promptFilesApi.upload(voice, no, file),
    onSuccess: onSound,
  });
  const recording = seconds !== null;

  // Never keep the microphone when the dialog is closed.
  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
      recorder.current?.cancel();
    };
  }, []);

  async function start() {
    setProblem(null);
    setStarting(true);
    upload.reset();
    try {
      const started = await record();
      if (gone.current) {
        started.cancel();
        return;
      }
      recorder.current = started;
      setSeconds(0);
    } catch (error) {
      setProblem(micProblem(error));
    } finally {
      setStarting(false);
    }
  }

  async function stop() {
    const current = recorder.current;
    if (!current) return;
    recorder.current = null;
    setSeconds(null);
    try {
      const file = await current.stop();
      if (!gone.current) upload.mutate(file);
    } catch (error) {
      setProblem(micProblem(error));
    }
  }

  const stopRef = useRef(stop);
  useEffect(() => {
    stopRef.current = stop;
  });
  useEffect(() => {
    if (!recording) return;
    const started = Date.now();
    const timer = setInterval(() => {
      const now = Math.floor((Date.now() - started) / 1000);
      setSeconds((s) => (s === null ? null : now));
      if (now >= MAX_SECONDS - 1) void stopRef.current();
    }, 250);
    return () => clearInterval(timer);
  }, [recording]);

  const time = formatDuration((seconds ?? 0) * 1000);
  return (
    <div className="space-y-4">
      {upload.isError && <ErrorAlert error={upload.error} known={PROMPT_FILE_ERRORS} />}
      {problem && (
        <p role="alert" className={note.warn}>
          {t(`promptList.mic.${problem}`)}
        </p>
      )}
      {problem !== "insecure" && (
        <>
          <p className="text-sm">{t("promptList.mic.help")}</p>
          <div className="flex items-center gap-3">
            <button
              type="button"
              className={recording ? btn.danger : btn.primary}
              disabled={starting || upload.isPending}
              onClick={() => void (recording ? stop() : start())}
            >
              {t(recording ? "promptList.mic.stop" : "promptList.mic.start")}
            </button>
            {recording && <span>{t("promptList.mic.recording", { time })}</span>}
            {upload.isPending && <span role="status">{t("sounds.uploading")}</span>}
          </div>
        </>
      )}
      <Buttons onCancel={onCancel} />
    </div>
  );
}

function FromPhone({ voice, no, onArmed, onSound, onCancel }: SourceProps & { onArmed: (token: string) => void }) {
  const { t, i18n } = useTranslation();
  const extensions = useQuery({ queryKey: ["extensions", "all"], queryFn: extensionsApi.all });
  const enabled = (extensions.data ?? []).filter((x) => x.enabled);
  const [chosen, setChosen] = useState("");
  const extension = chosen || enabled[0]?.number || "";
  const arm = useMutation({
    mutationFn: () => promptFilesApi.record(voice, no, extension),
    onSuccess: (data) => onArmed(data.token),
  });
  const token = arm.data?.token;
  const sound = useQuery({
    queryKey: ["promptRecording", token],
    queryFn: () => promptFilesApi.arrived(token as string),
    enabled: !!token,
    retry: false,
    refetchInterval: (query) => (query.state.data || query.state.error ? false : POLL_MS),
  });
  const onSoundRef = useRef(onSound);
  useEffect(() => {
    onSoundRef.current = onSound;
  });
  useEffect(() => {
    if (sound.data) onSoundRef.current(sound.data);
  }, [sound.data]);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (extension) arm.mutate();
  }

  const waiting = !!arm.data && !sound.isError;
  const until = arm.data && formatTime(arm.data.until, i18n.language, { hour: "2-digit", minute: "2-digit" });
  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {extensions.isError && <ErrorAlert error={extensions.error} known={PROMPT_FILE_ERRORS} />}
      {arm.isError && <ErrorAlert error={arm.error} known={PROMPT_FILE_ERRORS} />}
      {sound.isError && <ErrorAlert error={sound.error} known={PROMPT_FILE_ERRORS} />}
      <p className="text-sm">{t("promptList.phone.help")}</p>
      {waiting ? (
        <p role="status" className={note.info}>
          {t("promptList.phone.waiting", { extension: arm.data?.extension, until })}
        </p>
      ) : extensions.data && enabled.length === 0 ? (
        <EmptyNote>{t("sounds.form.noExtension")}</EmptyNote>
      ) : (
        <Field id="prompt-extension" label={t("sounds.field.extension")}>
          <select
            id="prompt-extension"
            className={inputClass}
            value={extension}
            onChange={(e) => setChosen(e.target.value)}
          >
            {enabled.map((x) => (
              <option key={x.number} value={x.number}>
                {`${x.number} · ${x.display_name}`}
              </option>
            ))}
          </select>
        </Field>
      )}
      <Buttons
        label={waiting ? undefined : t("promptList.phone.start")}
        busy={arm.isPending || !extension}
        onCancel={onCancel}
      />
    </form>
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

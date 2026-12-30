import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { type Extension, extensionsApi } from "../../api/extensions";
import {
  formatDuration,
  IVR_ERRORS,
  MAX_UPLOAD_BYTES,
  type Recording,
  type Sound,
  soundsApi,
  validLabel,
} from "../../api/ivr";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import {
  describedBy,
  EmptyNote,
  ErrorAlert,
  Field,
  note,
  rowClass,
  tableWrap,
  theadClass,
} from "../../components/Form";
import { Spinner } from "../../components/Spinner";
import { formatTime } from "../../format";

type Open =
  | { kind: "create" }
  | { kind: "rename"; sound: Sound }
  | { kind: "upload"; sound: Sound }
  | { kind: "record"; sound: Sound }
  | { kind: "delete"; sound: Sound }
  | null;

export function SoundsPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const canManage = can("sounds.manage");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const recording = useQuery({
    queryKey: ["sounds", "recording"],
    queryFn: soundsApi.recording,
    // While a phone may record, look for the new audio every few seconds.
    refetchInterval: (q) => (q.state.data ? 5_000 : false),
  });
  const armed = recording.data ?? null;
  const sounds = useQuery({
    queryKey: ["sounds", "list"],
    queryFn: soundsApi.list,
    refetchInterval: armed ? 5_000 : false,
  });
  const extensions = useQuery({ queryKey: ["extensions", "all"], queryFn: extensionsApi.all, enabled: canManage });
  const close = () => setOpen(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["sounds"] });

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="me-auto text-2xl font-bold">{t("sounds.title")}</h1>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => setOpen({ kind: "create" })}>
            {t("sounds.create")}
          </button>
        )}
      </div>
      <p className="text-sm text-ink2">{t("sounds.intro")}</p>
      {armed && <RecordingBanner armed={armed} sounds={sounds.data ?? []} canStop={canManage} onStopped={refresh} />}
      {sounds.isError && <ErrorAlert error={sounds.error} known={IVR_ERRORS} />}
      {sounds.isPending ? (
        <Spinner />
      ) : sounds.data?.length === 0 ? (
        <EmptyNote>{t("sounds.empty")}</EmptyNote>
      ) : (
        <div className={tableWrap}>
          <table className="stack w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("sounds.field.label")}</th>
                <th className="p-3 text-start">{t("sounds.field.duration")}</th>
                <th className="p-3 text-start">{t("sounds.field.source")}</th>
                <th className="p-3 text-start">{t("sounds.field.play")}</th>
                {canManage && <th className="p-3 text-end">{t("extensions.actions")}</th>}
              </tr>
            </thead>
            <tbody>
              {sounds.data?.map((sound) => (
                <tr key={sound.id} className={rowClass} data-testid={`sound-${sound.id}`}>
                  <td data-label={t("sounds.field.label")} className="p-3">{sound.label}</td>
                  <td data-label={t("sounds.field.duration")} className="p-3">
                    {sound.duration_ms == null ? t("sounds.noAudio") : formatDuration(sound.duration_ms)}
                  </td>
                  <td data-label={t("sounds.field.source")} className="p-3">{sound.source ? t(`sounds.source.${sound.source}`) : ""}</td>
                  <td data-label={t("sounds.field.play")} className="p-3">
                    {sound.duration_ms != null && (
                      <audio
                        controls
                        preload="none"
                        src={soundsApi.audioUrl(sound)}
                        aria-label={t("sounds.playLabel", { label: sound.label })}
                        className="h-8 max-w-56"
                      />
                    )}
                  </td>
                  {canManage && (
                    <td className="p-3">
                      <div className="flex flex-wrap justify-end gap-2">
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "upload", sound })}>
                          {t("sounds.upload")}
                        </button>
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "record", sound })}>
                          {t("sounds.record")}
                        </button>
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "rename", sound })}>
                          {t("sounds.rename")}
                        </button>
                        <button type="button" className={btn.small} onClick={() => setOpen({ kind: "delete", sound })}>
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

      {open?.kind === "create" && <SoundDialog onClose={close} />}
      {open?.kind === "rename" && <SoundDialog sound={open.sound} onClose={close} />}
      {open?.kind === "upload" && <UploadDialog sound={open.sound} onClose={close} />}
      {open?.kind === "record" && (
        <RecordDialog sound={open.sound} extensions={(extensions.data ?? []).filter((x) => x.enabled)} onClose={close} />
      )}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("sounds.deleteTitle", { label: open.sound.label })}
          message={t("sounds.deleteConfirm", { label: open.sound.label })}
          remove={() => soundsApi.remove(open.sound.id)}
          onDone={refresh}
          onClose={close}
          known={IVR_ERRORS}
        />
      )}
    </section>
  );
}

function RecordingBanner({
  armed,
  sounds,
  canStop,
  onStopped,
}: {
  armed: Recording;
  sounds: Sound[];
  canStop: boolean;
  onStopped: () => void;
}) {
  const { t, i18n } = useTranslation();
  const label = sounds.find((s) => s.id === armed.sound_id)?.label ?? String(armed.sound_id);
  const until = formatTime(armed.until, i18n.language, { hour: "2-digit", minute: "2-digit" });
  const stop = useMutation({ mutationFn: soundsApi.stopRecording, onSuccess: onStopped });
  return (
    <div role="status" className={`${note.ask} space-y-2`}>
      <p>{t("sounds.armed", { extension: armed.extension, label, until })}</p>
      <p className="text-sm text-ink2">{t("sounds.armedHow")}</p>
      {stop.isError && <ErrorAlert error={stop.error} known={IVR_ERRORS} />}
      {canStop && (
        <button type="button" className={btn.small} disabled={stop.isPending} onClick={() => stop.mutate()}>
          {t("sounds.stopRecording")}
        </button>
      )}
    </div>
  );
}

/** New sound (label and an optional file), or rename one. */
function SoundDialog({ sound, onClose }: { sound?: Sound; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [label, setLabel] = useState(sound?.label ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [touched, setTouched] = useState(false);
  const labelError = validLabel(label) ? undefined : "trunks.form.labelInvalid";
  const fileError = file && file.size > MAX_UPLOAD_BYTES ? "sounds.form.tooLarge" : undefined;
  const save = useMutation({
    mutationFn: async () => {
      if (sound) {
        await soundsApi.rename(sound.id, label.trim());
        return;
      }
      const created = await soundsApi.create(label.trim());
      // The sound exists even if the upload fails; the list shows it without audio.
      void queryClient.invalidateQueries({ queryKey: ["sounds"] });
      if (file) await soundsApi.upload(created.id, file);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["sounds"] });
      onClose();
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!labelError && !fileError) save.mutate();
  }

  const shownLabel = touched ? labelError : undefined;
  const labelAria = describedBy("sound-label", shownLabel, true);
  return (
    <Dialog title={sound ? t("sounds.renameTitle", { label: sound.label }) : t("sounds.createTitle")} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && <ErrorAlert error={save.error} known={IVR_ERRORS} />}
        <Field id="sound-label" label={t("sounds.field.label")} error={shownLabel} help={t("sounds.form.labelHelp")}>
          <input
            id="sound-label"
            className={inputClass}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            {...labelAria}
          />
        </Field>
        {!sound && <FileField file={file} setFile={setFile} error={fileError} />}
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

function FileField({ setFile, error }: { file: File | null; setFile: (f: File | null) => void; error?: string }) {
  const { t } = useTranslation();
  const fileAria = describedBy("sound-file", error, true);
  return (
    <Field id="sound-file" label={t("sounds.field.file")} error={error} help={t("sounds.form.fileHelp")}>
      <input
        id="sound-file"
        type="file"
        accept="audio/*,.wav,.mp3,.ogg,.oga,.opus,.m4a,.flac"
        className={inputClass}
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        {...fileAria}
      />
    </Field>
  );
}

function UploadDialog({ sound, onClose }: { sound: Sound; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [touched, setTouched] = useState(false);
  const fileError = !file ? "sounds.form.fileNeeded" : file.size > MAX_UPLOAD_BYTES ? "sounds.form.tooLarge" : undefined;
  const save = useMutation({
    mutationFn: () => soundsApi.upload(sound.id, file as File),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["sounds"] });
      onClose();
    },
  });
  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!fileError) save.mutate();
  }
  return (
    <Dialog title={t("sounds.uploadTitle", { label: sound.label })} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && <ErrorAlert error={save.error} known={IVR_ERRORS} />}
        {sound.duration_ms != null && <p className="text-sm">{t("sounds.form.replaces")}</p>}
        <FileField file={file} setFile={setFile} error={touched ? fileError : undefined} />
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={save.isPending} className={btn.primary}>
            {save.isPending ? t("sounds.uploading") : t("sounds.upload")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function RecordDialog({ sound, extensions, onClose }: { sound: Sound; extensions: Extension[]; onClose: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [extension, setExtension] = useState(extensions[0]?.number ?? "");
  const save = useMutation({
    mutationFn: () => soundsApi.record(sound.id, extension),
    onSuccess: (data) => {
      queryClient.setQueryData(["sounds", "recording"], data);
      onClose();
    },
  });
  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (extension) save.mutate();
  }
  return (
    <Dialog title={t("sounds.recordTitle", { label: sound.label })} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {save.isError && <ErrorAlert error={save.error} known={IVR_ERRORS} />}
        <p className="text-sm">{t("sounds.form.recordHelp")}</p>
        {extensions.length === 0 ? (
          <EmptyNote>{t("sounds.form.noExtension")}</EmptyNote>
        ) : (
          <Field id="record-extension" label={t("sounds.field.extension")}>
            <select
              id="record-extension"
              className={inputClass}
              value={extension}
              onChange={(e) => setExtension(e.target.value)}
            >
              {extensions.map((x) => (
                <option key={x.number} value={x.number}>
                  {`${x.number} · ${x.display_name}`}
                </option>
              ))}
            </select>
          </Field>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={save.isPending || !extension} className={btn.primary}>
            {t("sounds.startRecording")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

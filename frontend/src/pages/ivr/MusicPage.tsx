import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { formatDuration, validLabel } from "../../api/ivr";
import { MAX_TRACK_BYTES, type Music, MUSIC_ERRORS, musicApi, type MusicLibrary, musicName, type Track } from "../../api/music";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { card, describedBy, EmptyNote, ErrorAlert, Field, note } from "../../components/Form";
import { MusicOptions } from "../../components/MusicOptions";
import { Spinner } from "../../components/Spinner";

type Open =
  | { kind: "create" }
  | { kind: "rename" | "add" | "delete"; music: Music }
  | { kind: "renameTrack" | "deleteTrack"; music: Music; track: Track }
  | null;

function useMegabytes() {
  const { i18n } = useTranslation();
  return (bytes: number) => (bytes / 1024 ** 2).toLocaleString(i18n.language, { maximumFractionDigits: 1 });
}

export function MusicPage() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const canManage = can("sounds.manage");
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<Open>(null);
  const library = useQuery({ queryKey: ["music"], queryFn: musicApi.list });
  const own = library.data?.music.filter((m) => !m.ready) ?? [];
  const ready = library.data?.music.filter((m) => m.ready) ?? [];
  const close = () => setOpen(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["music"] });

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="me-auto text-2xl font-bold">{t("music.title")}</h1>
        {canManage && (
          <button type="button" className={btn.primary} onClick={() => setOpen({ kind: "create" })}>
            {t("music.create")}
          </button>
        )}
      </div>
      <p className="text-sm text-ink2">{t("music.intro")}</p>
      {library.isError && <ErrorAlert error={library.error} known={MUSIC_ERRORS} />}
      {library.isPending && <Spinner />}
      {library.data && (
        <>
          <div className="grid gap-4 md:grid-cols-2">
            <HoldChoice library={library.data} canManage={canManage} />
            <Space library={library.data} />
          </div>
          {own.length === 0 && <EmptyNote>{t("music.empty")}</EmptyNote>}
          {own.map((m) => (
            <MusicCard key={m.id} music={m} canManage={canManage} setOpen={setOpen} />
          ))}
          {ready.length > 0 && <ReadyMusic music={ready} />}
        </>
      )}

      {open?.kind === "create" && (
        <NameDialog
          title={t("music.create")}
          save={(name) => musicApi.create(name)}
          // The next step is a track: without one the music cannot be chosen.
          onSaved={(made) => setOpen({ kind: "add", music: made as Music })}
          onClose={close}
        />
      )}
      {open?.kind === "rename" && (
        <NameDialog
          title={t("music.renameTitle", { name: open.music.name })}
          value={open.music.name}
          save={(name) => musicApi.change(open.music.id, { name })}
          onSaved={close}
          onClose={close}
        />
      )}
      {open?.kind === "renameTrack" && (
        <NameDialog
          title={t("music.renameTitle", { name: open.track.label })}
          value={open.track.label}
          save={(name) => musicApi.renameTrack(open.music.id, open.track.id, name)}
          onSaved={close}
          onClose={close}
        />
      )}
      {open?.kind === "add" && <AddDialog music={open.music} onClose={close} />}
      {open?.kind === "delete" && (
        <ConfirmDelete
          title={t("music.deleteTitle", { name: open.music.name })}
          message={t("music.deleteConfirm", { name: open.music.name })}
          remove={() => musicApi.remove(open.music.id)}
          onDone={refresh}
          onClose={close}
          known={MUSIC_ERRORS}
        />
      )}
      {open?.kind === "deleteTrack" && (
        <ConfirmDelete
          title={t("music.deleteTrackTitle", { name: open.track.label })}
          message={t("music.deleteTrackConfirm", { name: open.track.label })}
          remove={() => musicApi.removeTrack(open.music.id, open.track.id)}
          onDone={refresh}
          onClose={close}
          known={MUSIC_ERRORS}
        />
      )}
    </section>
  );
}

function HoldChoice({ library, canManage }: { library: MusicLibrary; canManage: boolean }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: musicApi.setHold,
    onSuccess: (data) => queryClient.setQueryData(["music"], data),
    onError: () => void queryClient.invalidateQueries({ queryKey: ["music"] }),
  });
  // While it is being saved the new choice shows, afterwards what the server has.
  const chosen = save.isPending ? save.variables : library.hold_music_id;
  return (
    <div className={`${card} space-y-2 p-4`}>
      <Field id="music-hold" label={t("music.hold")} help={t("music.holdHelp")}>
        <select
          id="music-hold"
          className={inputClass}
          value={chosen ?? ""}
          disabled={!canManage || save.isPending}
          onChange={(e) => save.mutate(e.target.value ? Number(e.target.value) : null)}
          aria-describedby="music-hold-help"
        >
          <MusicOptions library={library} chosen={chosen} />
        </select>
      </Field>
      {save.isError && <ErrorAlert error={save.error} known={MUSIC_ERRORS} />}
      <p role="status" className="text-sm text-good">
        {save.isSuccess ? t("music.saved") : ""}
      </p>
    </div>
  );
}

function Space({ library }: { library: MusicLibrary }) {
  const { t } = useTranslation();
  const mb = useMegabytes();
  const percent = Math.min(100, (library.used_bytes / library.max_bytes) * 100);
  const text = t("music.spaceOf", { used: mb(library.used_bytes), max: mb(library.max_bytes) });
  return (
    <div className={`${card} space-y-2 p-4`}>
      <div className="flex flex-wrap justify-between gap-2">
        <span className="text-sm font-medium">{t("music.space")}</span>
        <span>{text}</span>
      </div>
      <div
        role="meter"
        aria-label={t("music.space")}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(percent)}
        aria-valuetext={text}
        className="h-2 overflow-hidden rounded-full bg-key"
      >
        <div className={`h-full rounded-full ${percent >= 90 ? "bg-warn" : "bg-accent"}`} style={{ width: `${percent}%` }} />
      </div>
      <p className="text-sm text-muted">{t("music.spaceHelp")}</p>
    </div>
  );
}

function Badge({ children }: { children: ReactNode }) {
  return <span className="rounded bg-info-soft px-2 py-0.5 text-sm text-on-info-soft">{children}</span>;
}

function UsedBy({ music }: { music: Music }) {
  const { t } = useTranslation();
  return (
    <>
      {music.hold && <Badge>{t("music.usedByHold")}</Badge>}
      {music.queues.map((number) => (
        <Badge key={number}>{t("music.usedByQueue", { number })}</Badge>
      ))}
    </>
  );
}

/** Music that is part of RaushPBX: to choose and listen to, not to change. */
function ReadyMusic({ music }: { music: Music[] }) {
  const { t, i18n } = useTranslation();
  return (
    <article className={`${card} space-y-3 p-4`} data-testid="music-ready">
      <h2 className="text-lg font-semibold">{t("music.ready")}</h2>
      <p className="text-sm text-ink2">{t("music.readyHelp")}</p>
      <ul className="divide-y divide-line border-t border-line">
        {music.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2">
            <span className="flex min-w-32 flex-1 flex-wrap items-center gap-2">
              {musicName(m, i18n.language)}
              <UsedBy music={m} />
            </span>
            <span className="text-sm text-muted">{formatDuration(m.ready?.duration_ms ?? 0)}</span>
            <audio
              controls
              preload="none"
              src={musicApi.readyAudioUrl(m.id)}
              aria-label={t("sounds.playLabel", { label: musicName(m, i18n.language) })}
              className="h-8 max-w-56"
            />
          </li>
        ))}
      </ul>
    </article>
  );
}

function MusicCard({ music, canManage, setOpen }: { music: Music; canManage: boolean; setOpen: (o: Open) => void }) {
  const { t, i18n } = useTranslation();
  const mb = useMegabytes();
  const queryClient = useQueryClient();
  const change = useMutation({
    mutationFn: (body: { shuffle?: boolean; tracks?: number[] }) => musicApi.change(music.id, body),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["music"] }),
  });
  const ids = music.tracks.map((x) => x.id);
  function move(from: number, to: number) {
    const next = [...ids];
    next.splice(to, 0, ...next.splice(from, 1));
    change.mutate({ tracks: next });
  }
  const sum = (key: "duration_ms" | "bytes") => music.tracks.reduce((n, x) => n + x[key], 0);

  return (
    <article className={`${card} space-y-3 p-4`} data-testid={`music-${music.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold">{music.name}</h2>
        <UsedBy music={music} />
        {!music.hold && music.queues.length === 0 && <span className="text-sm text-muted">{t("music.notUsed")}</span>}
        {canManage && (
          <div className="ms-auto flex flex-wrap gap-2">
            <button type="button" className={btn.small} onClick={() => setOpen({ kind: "add", music })}>
              {t("music.add")}
            </button>
            <button type="button" className={btn.small} onClick={() => setOpen({ kind: "rename", music })}>
              {t("sounds.rename")}
            </button>
            <button type="button" className={btn.small} onClick={() => setOpen({ kind: "delete", music })}>
              {t("common.delete")}
            </button>
          </div>
        )}
      </div>
      {change.isError && <ErrorAlert error={change.error} known={MUSIC_ERRORS} />}
      {music.tracks.length === 0 ? (
        <p className="text-sm text-muted">{t("music.noTracks")}</p>
      ) : (
        <>
          <p className="text-sm text-ink2">
            {t("music.summary", {
              tracks: music.tracks.length.toLocaleString(i18n.language),
              length: formatDuration(sum("duration_ms")),
              size: mb(sum("bytes")),
            })}
          </p>
          <ol className="divide-y divide-line border-y border-line">
            {music.tracks.map((track, i) => (
              <li key={track.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2">
                <span className="min-w-32 flex-1 break-words">{track.label}</span>
                <span className="text-sm text-muted">{formatDuration(track.duration_ms)}</span>
                <audio
                  controls
                  preload="none"
                  src={musicApi.audioUrl(music.id, track.id)}
                  aria-label={t("sounds.playLabel", { label: track.label })}
                  className="h-8 max-w-56"
                />
                {canManage && (
                  <span className="flex gap-2">
                    {ids.length > 1 && (
                      <>
                        <button
                          type="button"
                          className={btn.small}
                          aria-label={t("music.up", { name: track.label })}
                          disabled={i === 0 || change.isPending}
                          onClick={() => move(i, i - 1)}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          className={btn.small}
                          aria-label={t("music.down", { name: track.label })}
                          disabled={i === ids.length - 1 || change.isPending}
                          onClick={() => move(i, i + 1)}
                        >
                          ↓
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      className={btn.small}
                      aria-label={t("music.renameTrack", { name: track.label })}
                      onClick={() => setOpen({ kind: "renameTrack", music, track })}
                    >
                      {t("sounds.rename")}
                    </button>
                    <button
                      type="button"
                      className={btn.small}
                      aria-label={t("music.deleteTrack", { name: track.label })}
                      onClick={() => setOpen({ kind: "deleteTrack", music, track })}
                    >
                      {t("common.delete")}
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ol>
          {music.tracks.length > 1 && (
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={change.isPending && change.variables.shuffle !== undefined ? change.variables.shuffle : music.shuffle}
                disabled={!canManage || change.isPending}
                onChange={(e) => change.mutate({ shuffle: e.target.checked })}
              />
              <span>{t("music.shuffle")}</span>
            </label>
          )}
        </>
      )}
    </article>
  );
}

function NameDialog({
  title,
  value = "",
  save,
  onSaved,
  onClose,
}: {
  title: string;
  value?: string;
  save: (name: string) => Promise<Music>;
  onSaved: (music: Music) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState(value);
  const [touched, setTouched] = useState(false);
  const error = validLabel(name) ? undefined : "trunks.form.labelInvalid";
  const shown = touched ? error : undefined;
  const aria = describedBy("music-name", shown, true);
  const mutation = useMutation({
    mutationFn: () => save(name.trim()),
    onSuccess: (music) => {
      void queryClient.invalidateQueries({ queryKey: ["music"] });
      onSaved(music);
    },
  });
  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!error) mutation.mutate();
  }
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {mutation.isError && <ErrorAlert error={mutation.error} known={MUSIC_ERRORS} />}
        <Field id="music-name" label={t("sounds.field.label")} error={shown} help={t("music.nameHelp")}>
          <input
            id="music-name"
            className={inputClass}
            value={name}
            onChange={(e) => setName(e.target.value)}
            {...aria}
          />
        </Field>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={mutation.isPending} className={btn.primary}>
            {mutation.isPending ? t("common.saving") : t("common.save")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Uploads the files one after the other; those that fail are named, the others stay. */
function AddDialog({ music, onClose }: { music: Music; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [files, setFiles] = useState<File[]>([]);
  const [touched, setTouched] = useState(false);
  const [at, setAt] = useState(0);
  const [failed, setFailed] = useState<{ name: string; error: unknown }[]>([]);
  const error =
    files.length === 0 ? "sounds.form.fileNeeded" : files.some((f) => f.size > MAX_TRACK_BYTES) ? "music.tooLarge" : undefined;
  const shown = touched ? error : undefined;
  const aria = describedBy("music-files", shown, true);
  const upload = useMutation({
    mutationFn: async () => {
      const wrong: { name: string; error: unknown }[] = [];
      for (const [i, file] of files.entries()) {
        setAt(i + 1);
        try {
          await musicApi.addTrack(music.id, file);
        } catch (e) {
          wrong.push({ name: file.name, error: e });
        }
      }
      return wrong;
    },
    onSuccess: (wrong) => {
      void queryClient.invalidateQueries({ queryKey: ["music"] });
      if (wrong.length === 0) onClose();
      else {
        setFailed(wrong);
        // Trying again sends only these.
        setFiles(files.filter((f) => wrong.some((w) => w.name === f.name)));
      }
    },
  });
  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (error) return;
    setFailed([]);
    upload.mutate();
  }
  const n = (value: number) => value.toLocaleString(i18n.language);
  return (
    <Dialog title={t("music.addTitle", { name: music.name })} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {failed.length > 0 && (
          <ul role="alert" className={`${note.bad} space-y-1`}>
            {failed.map((f, i) => (
              <li key={i}>
                {t("music.uploadFailed", { name: f.name })} {t(errorKey(f.error, MUSIC_ERRORS))}
              </li>
            ))}
          </ul>
        )}
        <Field id="music-files" label={t("music.files")} error={shown} help={t("music.filesHelp")}>
          <input
            id="music-files"
            type="file"
            multiple
            accept="audio/*,.wav,.mp3,.ogg,.oga,.opus,.m4a,.flac"
            className={inputClass}
            disabled={upload.isPending}
            onChange={(e) => {
              setFiles([...(e.target.files ?? [])]);
              setFailed([]);
            }}
            {...aria}
          />
        </Field>
        <p className={note.info}>{t("music.rights")}</p>
        <div className="flex items-center justify-end gap-2 pt-2">
          <span role="status" className="me-auto text-sm text-ink2">
            {upload.isPending ? t("music.uploading", { n: n(at), total: n(files.length) }) : ""}
          </span>
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={upload.isPending} className={btn.primary}>
            {t("sounds.upload")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, errorKey } from "../api/client";
import { MAX_ZIP_BYTES, type NewVoice, OWN_VOICE_ERRORS, ownVoicesApi, type ZipReport } from "../api/ownVoices";
import { btn, Dialog, inputClass } from "../components/Dialog";
import { describedBy, ErrorAlert, Field, note, rowClass, tableWrap, theadClass } from "../components/Form";
import { Spinner } from "../components/Spinner";

const POLL_MS = 1000;
const GENDERS = ["", "female", "male"] as const;

/** Name and origin of a new, empty voice. Its sounds come later: a ZIP file, or one by one. */
export function AddVoiceDialog({
  languages,
  onAdded,
  onClose,
}: {
  languages: string[];
  onAdded: (id: string) => void;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [form, setForm] = useState<NewVoice>({
    name: "",
    language: languages.includes(i18n.language) ? i18n.language : (languages[0] ?? "en"),
    gender: null,
    source: "",
    license: "",
  });
  const [touched, setTouched] = useState(false);
  const languageName = new Intl.DisplayNames([i18n.language], { type: "language" });
  const add = useMutation({
    mutationFn: () => ownVoicesApi.add(form),
    onSuccess: ({ id }) => onAdded(id),
  });
  const set = (change: Partial<NewVoice>) => setForm((f) => ({ ...f, ...change }));

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (form.name.trim()) add.mutate();
  }

  const nameError = touched && !form.name.trim() ? "ownVoice.nameNeeded" : undefined;
  const aria = describedBy("voice-name", nameError);
  const licenseAria = describedBy("voice-license", undefined, true);
  return (
    <Dialog title={t("ownVoice.add")} onClose={onClose}>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <p className="text-sm">{t("ownVoice.intro")}</p>
        {add.isError && <ErrorAlert error={add.error} known={OWN_VOICE_ERRORS} />}
        <Field id="voice-name" label={t("ownVoice.name")} error={nameError}>
          <input
            id="voice-name"
            className={inputClass}
            maxLength={60}
            value={form.name}
            onChange={(e) => set({ name: e.target.value })}
            {...aria}
          />
        </Field>
        <Field id="voice-language" label={t("ownVoice.language")}>
          <select
            id="voice-language"
            className={inputClass}
            value={form.language}
            onChange={(e) => set({ language: e.target.value })}
          >
            {languages.map((l) => (
              <option key={l} value={l}>
                {languageName.of(l) ?? l}
              </option>
            ))}
          </select>
        </Field>
        <Field id="voice-gender" label={t("ownVoice.gender")}>
          <select
            id="voice-gender"
            className={inputClass}
            value={form.gender ?? ""}
            onChange={(e) => set({ gender: (e.target.value || null) as NewVoice["gender"] })}
          >
            {GENDERS.map((g) => (
              <option key={g} value={g}>
                {t(`ownVoice.genders.${g || "none"}`)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="voice-source" label={t("ownVoice.source")}>
          <input
            id="voice-source"
            className={inputClass}
            maxLength={200}
            value={form.source}
            onChange={(e) => set({ source: e.target.value })}
          />
        </Field>
        <Field id="voice-license" label={t("ownVoice.license")} help={t("ownVoice.licenseHelp")}>
          <input
            id="voice-license"
            className={inputClass}
            maxLength={200}
            value={form.license}
            onChange={(e) => set({ license: e.target.value })}
            {...licenseAria}
          />
        </Field>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button type="submit" disabled={add.isPending} className={btn.primary}>
            {t("ownVoice.create")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Upload, look at the report, then use everything in one step or nothing. */
export function ZipDialog({
  voice,
  language,
  onDone,
  onClose,
}: {
  voice: string;
  language: string;
  onDone: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [file, setFile] = useState<File | null>(null);
  const [touched, setTouched] = useState(false);
  const [prepared, setPrepared] = useState(true);
  const fileError = !file ? "sounds.form.fileNeeded" : file.size > MAX_ZIP_BYTES ? "errors.prompts.zip_too_large" : undefined;
  const upload = useMutation({ mutationFn: () => ownVoicesApi.uploadZip(voice, file as File) });
  const token = upload.data?.token;
  const report = useQuery({
    queryKey: ["promptZip", token],
    queryFn: () => ownVoicesApi.zip(token as string),
    enabled: !!token,
    refetchInterval: (query) => (query.state.data?.working && !query.state.error ? POLL_MS : false),
  });
  const use = useMutation({
    mutationFn: () => ownVoicesApi.useZip(token as string, prepared),
    onSuccess: () => {
      onDone();
      onClose();
    },
  });

  function close() {
    // Not used: the server need not keep it. It removes it later anyway.
    if (token) void ownVoicesApi.cancelZip(token).catch(() => undefined);
    onClose();
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (token) {
      use.mutate();
      return;
    }
    setTouched(true);
    if (!fileError) upload.mutate();
  }

  const data = report.data;
  const usable = data && !data.working && !data.error ? data.prompts.filter((p) => !p.error).length : 0;
  const shownError = touched ? fileError : undefined;
  const aria = describedBy("voice-zip", shownError, true);
  return (
    <Dialog title={t("voiceZip.title")} onClose={close} wide>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        {upload.isError && <ErrorAlert error={upload.error} known={OWN_VOICE_ERRORS} />}
        {report.isError && <ErrorAlert error={report.error} known={OWN_VOICE_ERRORS} />}
        {use.isError && <ErrorAlert error={use.error} known={OWN_VOICE_ERRORS} />}
        {!token ? (
          <Field id="voice-zip" label={t("voiceZip.file")} error={shownError} help={t("voiceZip.fileHelp")}>
            <input
              id="voice-zip"
              type="file"
              accept=".zip,application/zip"
              className={inputClass}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              {...aria}
            />
          </Field>
        ) : !data ? (
          !report.isError && <Spinner />
        ) : data.working ? (
          <p role="status">{t("voiceZip.working", { done: data.done, total: data.total })}</p>
        ) : data.error ? (
          <ErrorAlert error={new ApiError(422, data.error, "")} known={OWN_VOICE_ERRORS} />
        ) : (
          <Report token={token} data={data} language={language} prepared={prepared} onPrepared={setPrepared} />
        )}
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={close} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          {token ? (
            <button type="submit" disabled={usable === 0 || use.isPending} className={btn.primary}>
              {t("voiceZip.use", { count: usable })}
            </button>
          ) : (
            <button type="submit" disabled={upload.isPending} className={btn.primary}>
              {upload.isPending ? t("sounds.uploading") : t("voiceZip.check")}
            </button>
          )}
        </div>
      </form>
    </Dialog>
  );
}

function Report({
  token,
  data,
  language,
  prepared,
  onPrepared,
}: {
  token: string;
  data: ZipReport;
  language: string;
  prepared: boolean;
  onPrepared: (prepared: boolean) => void;
}) {
  const { t } = useTranslation();
  const good = data.prompts.filter((p) => !p.error);
  const replaced = good.filter((p) => p.replaces).length;
  const lists = [
    { key: "doubled", names: data.doubled, count: data.doubled.length },
    { key: "twice", names: data.twice, count: data.twice.length },
    { key: "unknown", names: data.unknown, count: data.unknown_count },
  ].filter((l) => l.count > 0);
  return (
    <>
      <ul className="list-disc space-y-1 ps-5">
        <li>{t("voiceZip.known", { count: good.length, replaced })}</li>
        <li>{t("voiceZip.missing", { count: data.missing })}</li>
        {data.ignored > 0 && <li>{t("voiceZip.ignored", { count: data.ignored })}</li>}
      </ul>
      {lists.map((l) => (
        <details key={l.key}>
          <summary className="cursor-pointer">{t(`voiceZip.lists.${l.key}`, { count: l.count })}</summary>
          <ul className="ps-5 text-sm">
            {l.names.map((name) => (
              <li key={name}>
                <bdi dir="ltr" className="break-all">{name}</bdi>
              </li>
            ))}
          </ul>
        </details>
      ))}
      <label className="flex min-h-11 items-center gap-2">
        <input type="checkbox" checked={prepared} onChange={(e) => onPrepared(e.target.checked)} />
        {t("voiceZip.prepare")}
      </label>
      <p className="text-sm text-muted">{t("voiceZip.prepareHelp")}</p>
      {data.prompts.length > 0 && (
        <div className={`${tableWrap} max-h-80 overflow-y-auto`}>
          <table className="stack w-full text-sm">
            <thead className={theadClass}>
              <tr>
                <th className="p-3 text-start">{t("promptList.no")}</th>
                <th className="p-3 text-start">{t("promptList.text")}</th>
                <th className="p-3 text-start">{t("voiceZip.result")}</th>
                <th className="p-3 text-start">{t("prompts.play")}</th>
              </tr>
            </thead>
            <tbody>
              {data.prompts.map((p) => {
                const url = ownVoicesApi.zipUrl(token, p.no, prepared);
                const errorText = p.error && t(errorKey(new ApiError(422, p.error, ""), OWN_VOICE_ERRORS));
                return (
                  <tr key={p.no} className={rowClass}>
                    <td data-label={t("promptList.no")} className="p-3">{p.no}</td>
                    <td data-label={t("promptList.text")} className="p-3">
                      <span lang={language} dir="auto" className="block">
                        {p.text}
                      </span>
                      <bdi dir="ltr" className="text-xs text-muted">{p.name}</bdi>
                    </td>
                    <td data-label={t("voiceZip.result")} className="p-3">
                      {errorText ? (
                        <span className="text-bad">{errorText}</span>
                      ) : (
                        <>
                          {t(p.replaces ? "voiceZip.replaces" : "voiceZip.new")}
                          {p.problems.map((x) => (
                            <span key={x} className="block text-warn">
                              {t(`promptList.problems.${x}`)}
                            </span>
                          ))}
                        </>
                      )}
                    </td>
                    <td data-label={t("prompts.play")} className="p-3">
                      {!p.error && (
                        <audio controls preload="none" src={url} aria-label={p.text} className="h-10 w-52 max-w-full" />
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className={note.info}>{t("voiceZip.nothingYet")}</p>
    </>
  );
}

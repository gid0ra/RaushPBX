import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { firstVoice, type Voice } from "../api/prompts";
import { btn, inputClass } from "./Dialog";
import { Field } from "./Form";

/** Language of the phone prompts, and one of its voices with a sample to listen to. */
export function VoicePicker({
  id,
  voices,
  value,
  onChange,
  sampleUrl,
}: {
  id: string;
  voices: Voice[];
  value: string;
  onChange: (voice: string) => void;
  sampleUrl: (voice: string) => string;
}) {
  const { t, i18n } = useTranslation();
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const language = voices.find((v) => v.id === value)?.language ?? "en";
  const languages = [...new Set(voices.map((v) => v.language))];
  const languageName = new Intl.DisplayNames([i18n.language], { type: "language" });
  const nameOf = (v: Voice) => v.names[i18n.language] ?? v.names.en;

  useEffect(() => {
    const player = audio.current;
    return () => player?.pause();
  }, []);

  /** One player for all samples: starting one stops the other. */
  async function play(voice: string) {
    const player = audio.current;
    if (!player) return;
    setFailed(null);
    if (playing === voice) {
      player.pause();
      setPlaying(null);
      return;
    }
    player.src = sampleUrl(voice);
    setPlaying(voice);
    try {
      await player.play();
    } catch (error) {
      // Another sample was started meanwhile: not a failure of this one.
      if (error instanceof DOMException && error.name === "AbortError") return;
      setPlaying(null);
      setFailed(voice);
    }
  }

  return (
    <div className="space-y-4">
      <Field id={`${id}-language`} label={t("prompts.language")}>
        <select
          id={`${id}-language`}
          className={inputClass}
          value={language}
          onChange={(e) => onChange(firstVoice(voices, e.target.value)?.id ?? value)}
        >
          {languages.map((code) => (
            <option key={code} value={code}>
              {languageName.of(code) ?? code}
            </option>
          ))}
        </select>
      </Field>
      <fieldset>
        <legend className="text-sm font-medium">{t("prompts.voice")}</legend>
        <ul className="divide-y divide-line">
          {voices
            .filter((v) => v.language === language)
            .map((v) => (
              <li key={v.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <label className="flex min-h-11 items-center gap-2">
                  <input type="radio" name={`${id}-voice`} checked={v.id === value} onChange={() => onChange(v.id)} />
                  {nameOf(v)}
                </label>
                <button
                  type="button"
                  className={btn.secondary}
                  aria-label={t(playing === v.id ? "prompts.stopLabel" : "prompts.playLabel", { voice: nameOf(v) })}
                  onClick={() => void play(v.id)}
                >
                  {t(playing === v.id ? "prompts.stop" : "prompts.play")}
                </button>
                {failed === v.id && (
                  <p role="alert" className="basis-full text-sm text-bad">
                    {t("prompts.sampleFailed")}
                  </p>
                )}
              </li>
            ))}
        </ul>
      </fieldset>
      <audio ref={audio} onEnded={() => setPlaying(null)} />
    </div>
  );
}

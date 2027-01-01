import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { type Call, formatSeconds } from "../../api/callRecords";
import { type Recording, RECORDING_ERRORS, RECORDINGS_KEY, recordingsApi } from "../../api/recordings";
import { useAuth } from "../../auth";
import { ConfirmDelete } from "../../components/ConfirmDelete";
import { btn } from "../../components/Dialog";
import { card, ErrorAlert, note } from "../../components/Form";
import { Icon } from "../../components/Icon";
import { formatTime } from "../../format";

export const PLAY_ICON = "M7 4l13 8-13 8z";
const SPEEDS = [1, 1.25, 1.5, 2];
const SKIP = 10;
const WHEN = { dateStyle: "medium", timeStyle: "short" } as const;
const WIDTH = 900;
const ROW = 52;
/** One colour for each side; a third side (after a transfer) has its own. */
const COLORS = ["var(--rp-chart1)", "var(--rp-chart2)", "var(--rp-chart3)"];
const EXTENSION = /^1[0-9]{3}$/;

/** Everybody who speaks, each once, with the picture of all their files together. */
export function voices(sides: string[], peaks: number[][]): { who: string; bars: number[] }[] {
  const found = new Map<string, number[]>();
  sides.forEach((who, n) => {
    const bars = peaks[n] ?? [];
    const known = found.get(who);
    found.set(who, known ? known.map((v, i) => Math.max(v, bars[i] ?? 0)) : bars);
  });
  return [...found].map(([who, bars]) => ({ who, bars }));
}

/** Where nothing was recorded, and because of whom. */
export function gaps(recording: Recording): { at: number; end: number; who: string }[] {
  return recording.parts
    .filter((p) => p.never !== null)
    .map((p) => {
      const next = recording.parts.filter((q) => q.never === null && q.at > p.at).map((q) => q.at);
      return { at: p.at, end: Math.min(recording.duration_ms, ...next), who: p.never! };
    });
}

/** Why (a part of) a call is not recorded, in words. */
export function useWhyNot() {
  const { t } = useTranslation();
  return (who: string) => (who === "queue" ? t("recordings.neverQueue") : t("recordings.never", { number: who }));
}

/** One recording: play, move, speed, download and delete. */
export function Player({ call, recording, onClose }: { call: Call; recording: Recording; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canDownload = can("recordings.download");
  const canDelete = can("recordings.delete");
  const queryClient = useQueryClient();
  const whyNot = useWhyNot();
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [now, setNow] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [deleting, setDeleting] = useState(false);
  const detail = useQuery({
    queryKey: [...RECORDINGS_KEY, recording.id],
    queryFn: () => recordingsApi.get(recording.id),
    staleTime: Infinity,
  });

  const total = recording.duration_ms / 1000;
  const shown = detail.data ? voices(detail.data.sides, detail.data.peaks) : [];
  const outside = call.direction === "inbound" ? call.from_number : call.to_number;
  const name = (who: string) =>
    EXTENSION.test(who) ? t("recordings.extension", { number: who }) : t("recordings.outside", { number: outside });
  const move = (to: number) => {
    const at = Math.min(Math.max(0, to), total);
    if (audio.current) audio.current.currentTime = at;
    setNow(at);
  };
  const toggle = () => {
    if (!audio.current) return;
    if (playing) audio.current.pause();
    else void audio.current.play()?.catch(() => setFailed(true));
  };
  const time = (s: number) => formatSeconds(s).replace(/\d/g, (d) => Number(d).toLocaleString(i18n.language));

  return (
    <section
      aria-label={t("recordings.player")}
      data-testid="player"
      className={`${card} sticky bottom-4 space-y-3 border border-line p-5 shadow-xl`}
    >
      <div className="flex flex-wrap items-center gap-2 pe-12">
        <div className="me-auto">
          <h2 className="text-lg font-semibold">
            <bdi dir="ltr">{call.from_number}</bdi> {t("recordings.to")} <bdi dir="ltr">{call.to_number}</bdi>
          </h2>
          <p className="text-[0.8125rem] text-muted">
            {formatTime(recording.started_at, i18n.language, WHEN)}
            {recording.state === "incomplete" && ` · ${t("recordings.incomplete")}`}
          </p>
        </div>
        <button type="button" className={btn.secondary} onClick={() => move(now - SKIP)}>
          {t("recordings.back")}
        </button>
        <button type="button" className={btn.primary} onClick={toggle}>
          {t(playing ? "recordings.pause" : "recordings.play")}
        </button>
        <button type="button" className={btn.secondary} onClick={() => move(now + SKIP)}>
          {t("recordings.forward")}
        </button>
        <button
          type="button"
          className={btn.secondary}
          onClick={() => {
            const next = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length];
            if (audio.current) audio.current.playbackRate = next;
            setSpeed(next);
          }}
        >
          {t("recordings.speed", { n: speed.toLocaleString(i18n.language) })}
        </button>
        <button
          type="button"
          onClick={onClose}
          aria-label={t("common.close")}
          className="absolute end-3 top-4 flex size-11 items-center justify-center rounded-full text-xl leading-none text-muted hover:bg-key"
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>
      <audio
        ref={audio}
        autoPlay
        src={recordingsApi.audioUrl(recording.id)}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
        onTimeUpdate={(e) => setNow(e.currentTarget.currentTime)}
        onError={() => setFailed(true)}
      />
      {failed && (
        <p role="alert" className={note.bad}>
          {t("recordings.cannotPlay")}
        </p>
      )}
      {detail.isError && <ErrorAlert error={detail.error} known={RECORDING_ERRORS} />}

      {/* Time runs from left to right, as on every player, also in Persian. */}
      <div dir="ltr">
        <div className="relative">
        {shown.length > 0 && (
          <svg
            aria-hidden="true"
            viewBox={`0 0 ${WIDTH} ${ROW * shown.length}`}
            preserveAspectRatio="none"
            className="block h-28 w-full"
          >
            {shown.map(({ who, bars }, row) => {
              const step = WIDTH / bars.length;
              const top = Math.max(1, ...bars);
              return bars.map((loud, i) => {
                const height = 2 + (loud / top) * (ROW - 12);
                return (
                  <rect
                    key={`${who}-${i}`}
                    x={i * step}
                    y={ROW * row + (ROW - height) / 2}
                    width={step * 0.6}
                    height={height}
                    rx={step * 0.3}
                    fill={COLORS[row % COLORS.length]}
                    opacity={i * step <= (now / total) * WIDTH ? 1 : 0.45}
                  />
                );
              });
            })}
          </svg>
        )}
        {gaps(recording).map((gap) => (
          <p
            key={gap.at}
            dir="auto"
            title={whyNot(gap.who)}
            className="absolute inset-y-0 flex items-center justify-center overflow-hidden rounded-md bg-warn-soft p-1 text-center text-[0.8125rem] text-on-warn-soft"
            style={{
              left: `${(gap.at / recording.duration_ms) * 100}%`,
              width: `${((gap.end - gap.at) / recording.duration_ms) * 100}%`,
            }}
          >
            {whyNot(gap.who)}
          </p>
        ))}
        </div>
        <input
          type="range"
          className="mt-1 block w-full accent-accent"
          aria-label={t("recordings.position")}
          aria-valuetext={t("recordings.positionOf", { now: time(now), total: time(total) })}
          min={0}
          max={total}
          step={0.1}
          value={Math.min(now, total)}
          onChange={(e) => move(Number(e.target.value))}
        />
      </div>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[0.8125rem]">
        {shown.map(({ who }, n) => (
          <span key={who} className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="size-2.5 rounded-full"
              style={{ background: COLORS[n % COLORS.length] }}
            />
            {name(who)}
          </span>
        ))}
        <span className="me-auto">{t("recordings.positionOf", { now: time(now), total: time(total) })}</span>
        {canDownload && (
          <>
            <a className={btn.small} href={recordingsApi.downloadUrl(recording.id, "mixed")} download>
              {t("recordings.download")}
            </a>
            <a className={btn.small} href={recordingsApi.downloadUrl(recording.id, "separate")} download>
              {t("recordings.downloadSides")}
            </a>
          </>
        )}
        {canDelete && (
          <button type="button" className={btn.small} onClick={() => setDeleting(true)}>
            {t("common.delete")}
          </button>
        )}
      </div>
      {deleting && (
        <ConfirmDelete
          title={t("recordings.deleteTitle")}
          message={t("recordings.deleteConfirm")}
          remove={() => recordingsApi.remove(recording.id)}
          onDone={() => {
            void queryClient.invalidateQueries({ queryKey: ["cdr"] });
            void queryClient.invalidateQueries({ queryKey: RECORDINGS_KEY });
            onClose();
          }}
          onClose={() => setDeleting(false)}
          known={RECORDING_ERRORS}
        />
      )}
    </section>
  );
}

/** Play, or in words why there is nothing to play. */
export function PlayCell({ call, onPlay }: { call: Call; onPlay: () => void }) {
  const { t } = useTranslation();
  const whyNot = useWhyNot();
  const recording = call.recording;
  if (!recording) return <>–</>;
  if (recording.state === "silent")
    return <span className="text-xs text-muted">{gaps(recording).slice(0, 1).map((gap) => whyNot(gap.who))}</span>;
  return (
    <button
      type="button"
      onClick={onPlay}
      aria-label={t("recordings.playCall", { from: call.from_number, to: call.to_number })}
      className="flex size-11 items-center justify-center rounded-full bg-accent text-on-accent hover:bg-accent-strong"
    >
      <Icon path={PLAY_ICON} size={16} />
    </button>
  );
}

import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "./client";

export type Track = { id: number; label: string; duration_ms: number; bytes: number };
export type Music = {
  id: number;
  name: string;
  shuffle: boolean;
  tracks: Track[];
  /** Numbers of the queues that play it. */
  queues: string[];
  hold: boolean;
  /** Only for ready-made music, which is part of RaushPBX: no tracks, and it cannot be changed. */
  ready?: { names: Record<string, string>; duration_ms: number } | null;
};

/** The name in the language of the panel. */
export const musicName = (m: Music, language: string) => m.ready?.names[language] ?? m.ready?.names.en ?? m.name;
export type MusicLibrary = {
  music: Music[];
  hold_music_id: number | null;
  /** What a new queue begins with. */
  new_queue_music_id: number | null;
  used_bytes: number;
  max_bytes: number;
};

export const MAX_TRACK_BYTES = 20 * 1024 * 1024;

export const musicApi = {
  list: () => apiGet<MusicLibrary>("/music"),
  create: (name: string) => apiPost<Music>("/music", { name }),
  change: (id: number, body: { name?: string; shuffle?: boolean; tracks?: number[] }) =>
    apiPatch<Music>(`/music/${id}`, body),
  remove: (id: number) => apiDelete(`/music/${id}`),
  setHold: (id: number | null) => apiPut<MusicLibrary>("/music/hold", { music_id: id }),
  addTrack: (id: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiPost<Music>(`/music/${id}/tracks`, form);
  },
  renameTrack: (id: number, track: number, label: string) =>
    apiPatch<Music>(`/music/${id}/tracks/${track}`, { label }),
  removeTrack: (id: number, track: number) => apiDelete(`/music/${id}/tracks/${track}`),
  audioUrl: (id: number, track: number) => `/api/music/${id}/tracks/${track}/audio`,
  readyAudioUrl: (id: number) => `/api/music/${id}/audio`,
};

/** Error codes the hold music page translates (errors.<code>). */
export const MUSIC_ERRORS = [
  "music.not_found",
  "music.track_not_found",
  "music.tracks_changed",
  "music.in_use",
  "music.ready",
  "music.empty",
  "music.silent",
  "music.too_large",
  "music.too_long",
  "music.too_many_tracks",
  "music.library_full",
  "sound.invalid_label",
  "sound.unsupported_format",
  "sound.invalid_file",
  "sound.convert_failed",
  "sound.converter_missing",
  "sound.storage_off",
  "auth.forbidden",
] as const;

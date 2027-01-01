import { useTranslation } from "react-i18next";

import { type MusicLibrary, musicName } from "../api/music";

/** The choices of a select for hold music: the standard music, every music with a track, and the ready-made. */
export function MusicOptions({ library, chosen }: { library?: MusicLibrary; chosen: number | null }) {
  const { t, i18n } = useTranslation();
  const usable = library?.music.filter((m) => m.ready || m.tracks.length > 0) ?? [];
  return (
    <>
      <option value="">{t("music.standard")}</option>
      {usable.map((m) => (
        <option key={m.id} value={m.id}>
          {musicName(m, i18n.language)}
        </option>
      ))}
      {/* Until the list is here the choice must not look like the standard music. */}
      {chosen != null && !usable.some((m) => m.id === chosen) && <option value={chosen}>…</option>}
    </>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import { type Prompts, PROMPTS_ERRORS, PROMPTS_KEY, promptsApi } from "../api/prompts";
import { btn } from "../components/Dialog";
import { card, ErrorAlert } from "../components/Form";
import { VoicePicker } from "../components/VoicePicker";

/** Admin: language and voice of what callers hear from the PBX itself. */
export function VoiceSettings() {
  const query = useQuery({ queryKey: PROMPTS_KEY, queryFn: promptsApi.get });
  if (!query.data) return null;
  return <VoiceForm current={query.data} />;
}

function VoiceForm({ current }: { current: Prompts }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [voice, setVoice] = useState(current.voice);
  const save = useMutation({
    mutationFn: () => promptsApi.save(voice),
    onSuccess: (data) => queryClient.setQueryData(PROMPTS_KEY, data),
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <form onSubmit={onSubmit} className={`${card} space-y-4 p-4`}>
      <h2 className="text-lg font-semibold">{t("prompts.title")}</h2>
      <p className="text-sm text-ink2">{t("prompts.help")}</p>
      {save.isError && <ErrorAlert error={save.error} known={PROMPTS_ERRORS} />}
      {save.isSuccess && (
        <p role="status" className="text-sm text-good">
          {t("prompts.saved")}
        </p>
      )}
      <VoicePicker
        id="prompts"
        voices={current.voices}
        value={voice}
        onChange={(v) => {
          setVoice(v);
          save.reset();
        }}
        sampleUrl={promptsApi.sampleUrl}
      />
      <div className="flex justify-end">
        <button type="submit" disabled={save.isPending} className={btn.primary}>
          {save.isPending ? t("common.saving") : t("common.save")}
        </button>
      </div>
    </form>
  );
}

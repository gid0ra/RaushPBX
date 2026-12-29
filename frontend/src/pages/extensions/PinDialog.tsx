import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { EXTENSION_ERRORS, extensionsApi } from "../../api/extensions";
import { btn, Dialog } from "../../components/Dialog";
import { SecretView } from "../../components/SecretView";
import { Spinner } from "../../components/Spinner";
import { note } from "../../components/Form";

/** Voicemail PIN of one extension (admin). Revealed on open, which the API audits. */
export function PinDialog({ number, onClose }: { number: string; onClose: () => void }) {
  const { t } = useTranslation();
  const [confirmRegenerate, setConfirmRegenerate] = useState(false);
  const reveal = useQuery({
    queryKey: ["extension-pin", number],
    queryFn: () => extensionsApi.revealPin(number),
    gcTime: 0,
    staleTime: Infinity,
  });
  const regenerate = useMutation({ mutationFn: () => extensionsApi.regeneratePin(number) });
  const pin = regenerate.data?.pin ?? reveal.data?.pin;
  const error = regenerate.error ?? reveal.error;

  return (
    <Dialog
      title={t("extensions.pinTitle", { number })}
      onClose={onClose}
      footer={
        <button type="button" onClick={onClose} className={btn.primary}>
          {t("common.done")}
        </button>
      }
    >
      <div className="space-y-4">
        {regenerate.isSuccess && (
          <p role="status" className="text-good">
            {t("extensions.pinRegenerated")}
          </p>
        )}
        {error && (
          <p role="alert" className="text-bad">
            {t(errorKey(error, EXTENSION_ERRORS))}
          </p>
        )}
        {pin ? <SecretView password={pin} /> : !error && <Spinner />}
        <p className="text-sm text-ink2">{t("extensions.pinHelp")}</p>
        {!confirmRegenerate ? (
          <button type="button" onClick={() => setConfirmRegenerate(true)} className={btn.small}>
            {t("extensions.pinRegenerate")}
          </button>
        ) : (
          <div className={`${note.ask} space-y-2`}>
            <p>{t("extensions.pinRegenerateConfirm")}</p>
            <div className="flex gap-2">
              <button
                type="button"
                className={btn.danger}
                disabled={regenerate.isPending}
                onClick={() => {
                  setConfirmRegenerate(false);
                  regenerate.mutate();
                }}
              >
                {t("extensions.pinRegenerate")}
              </button>
              <button type="button" className={btn.secondary} onClick={() => setConfirmRegenerate(false)}>
                {t("common.cancel")}
              </button>
            </div>
          </div>
        )}
      </div>
    </Dialog>
  );
}

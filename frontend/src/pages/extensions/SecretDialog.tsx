import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { EXTENSION_ERRORS, extensionsApi } from "../../api/extensions";
import { btn, Dialog } from "../../components/Dialog";
import { SecretView } from "../../components/SecretView";
import { Spinner } from "../../components/Spinner";

/**
 * SIP password of one extension (admin). With `initial` (just created) nothing is
 * fetched; otherwise the password is revealed on open, which the API audits.
 */
export function SecretDialog({
  number,
  initial,
  onClose,
}: {
  number: string;
  initial?: string;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [confirmRegenerate, setConfirmRegenerate] = useState(false);
  const reveal = useQuery({
    queryKey: ["extension-secret", number],
    queryFn: () => extensionsApi.reveal(number),
    enabled: !initial,
    gcTime: 0,
    staleTime: Infinity,
  });
  const regenerate = useMutation({ mutationFn: () => extensionsApi.regenerate(number) });
  const password = regenerate.data?.password ?? initial ?? reveal.data?.password;
  const error = regenerate.error ?? reveal.error;

  return (
    <Dialog
      title={t("extensions.secretTitle", { number })}
      onClose={onClose}
      footer={
        <button type="button" onClick={onClose} className={btn.primary}>
          {t("common.done")}
        </button>
      }
    >
      <div className="space-y-4">
        {initial && <p>{t("extensions.createdNote")}</p>}
        {regenerate.isSuccess && (
          <p role="status" className="text-emerald-700 dark:text-emerald-400">
            {t("extensions.regenerated")}
          </p>
        )}
        {error && (
          <p role="alert" className="text-red-700 dark:text-red-400">
            {t(errorKey(error, EXTENSION_ERRORS))}
          </p>
        )}
        {password ? <SecretView password={password} /> : !error && <Spinner />}
        <p className="text-sm text-slate-600 dark:text-slate-300">{t("extensions.secretHelp")}</p>
        {!confirmRegenerate ? (
          <button type="button" onClick={() => setConfirmRegenerate(true)} className={btn.small}>
            {t("extensions.regenerate")}
          </button>
        ) : (
          <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 dark:border-amber-700 dark:bg-amber-900/30">
            <p>{t("extensions.regenerateConfirm")}</p>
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
                {t("extensions.regenerate")}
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

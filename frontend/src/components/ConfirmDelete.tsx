import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { btn, Dialog } from "./Dialog";
import { ErrorAlert } from "./Form";

/** Asks before deleting; `remove` runs on confirm and the dialog closes when it succeeds. */
export function ConfirmDelete({
  title,
  message,
  remove,
  onDone,
  onClose,
  known,
}: {
  title: string;
  message: string;
  remove: () => Promise<void>;
  onDone: () => void;
  onClose: () => void;
  known: readonly string[];
}) {
  const { t } = useTranslation();
  const mutation = useMutation({
    mutationFn: remove,
    onSuccess: () => {
      onDone();
      onClose();
    },
  });
  return (
    <Dialog
      title={title}
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button
            type="button"
            onClick={() => mutation.mutate()}
            disabled={mutation.isPending}
            className={btn.danger}
          >
            {t("common.delete")}
          </button>
        </>
      }
    >
      <p>{message}</p>
      {mutation.isError && (
        <div className="mt-3">
          <ErrorAlert error={mutation.error} known={known} />
        </div>
      )}
    </Dialog>
  );
}

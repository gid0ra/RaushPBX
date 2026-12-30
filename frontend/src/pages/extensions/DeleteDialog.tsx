import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { type Extension, EXTENSION_ERRORS, extensionsApi } from "../../api/extensions";
import { btn, Dialog } from "../../components/Dialog";

export function DeleteDialog({
  extension,
  onClose,
  onDeleted,
}: {
  extension: Extension;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: () => extensionsApi.remove(extension.number),
    onSuccess: () => {
      onDeleted();
      void queryClient.invalidateQueries({ queryKey: ["extensions"] });
      onClose();
    },
  });
  return (
    <Dialog
      title={t("extensions.deleteTitle", { number: extension.number })}
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose} className={btn.secondary}>
            {t("common.cancel")}
          </button>
          <button
            type="button"
            onClick={() => remove.mutate()}
            disabled={remove.isPending}
            className={btn.danger}
          >
            {t("common.delete")}
          </button>
        </>
      }
    >
      <p>{t("extensions.deleteConfirm", { number: extension.number, name: extension.display_name })}</p>
      {remove.isError && (
        <p role="alert" className="mt-3 text-bad">
          {t(errorKey(remove.error, EXTENSION_ERRORS))}
        </p>
      )}
    </Dialog>
  );
}

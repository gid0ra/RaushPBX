import { useTranslation } from "react-i18next";

import { note } from "./Form";
import { useLeaveGuard } from "./Unsaved";

/** Says that a form has changes which are not saved, and asks before the page is left. */
export function UnsavedChanges({ dirty }: { dirty: boolean }) {
  const { t } = useTranslation();
  const question = useLeaveGuard(dirty);
  return (
    <>
      {dirty && (
        <p role="status" className={`${note.warn} text-sm`}>
          {t("unsaved.note")}
        </p>
      )}
      {question}
    </>
  );
}

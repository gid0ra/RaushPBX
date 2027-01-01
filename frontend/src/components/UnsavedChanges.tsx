import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useBlocker } from "react-router";

import { btn, Dialog } from "./Dialog";
import { note } from "./Form";

/** Says that a form has changes which are not saved, and asks before the page is left. */
export function UnsavedChanges({ dirty }: { dirty: boolean }) {
  const { t } = useTranslation();
  // Signing out, or a session that ended, is never held up.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty &&
      nextLocation.pathname !== currentLocation.pathname &&
      nextLocation.pathname !== "/login",
  );

  // Closing the tab or loading it again: the browser asks, in its own words.
  useEffect(() => {
    if (!dirty) return;
    const ask = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [dirty]);

  return (
    <>
      {dirty && (
        <p role="status" className={`${note.warn} text-sm`}>
          {t("unsaved.note")}
        </p>
      )}
      {blocker.state === "blocked" && (
        <Dialog
          title={t("unsaved.title")}
          onClose={blocker.reset}
          footer={
            <>
              <button type="button" onClick={blocker.reset} className={btn.primary}>
                {t("unsaved.stay")}
              </button>
              <button type="button" onClick={blocker.proceed} className={btn.secondary}>
                {t("unsaved.leave")}
              </button>
            </>
          }
        >
          <p>{t("unsaved.question")}</p>
        </Dialog>
      )}
    </>
  );
}

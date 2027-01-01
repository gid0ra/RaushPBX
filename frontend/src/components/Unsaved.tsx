import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useBlocker } from "react-router";

import { btn, Dialog } from "./Dialog";

/** Asks before changes that are not saved are lost. */
export function LeaveDialog({ onStay, onLeave }: { onStay: () => void; onLeave: () => void }) {
  const { t } = useTranslation();
  return (
    <Dialog
      title={t("unsaved.title")}
      onClose={onStay}
      footer={
        <>
          <button type="button" onClick={onStay} className={btn.primary}>
            {t("unsaved.stay")}
          </button>
          <button type="button" onClick={onLeave} className={btn.secondary}>
            {t("unsaved.leave")}
          </button>
        </>
      }
    >
      <p>{t("unsaved.question")}</p>
    </Dialog>
  );
}

/** Another page, closing the tab and loading it again: asks first while `dirty`. */
export function useLeaveGuard(dirty: boolean) {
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
  return blocker.state === "blocked" ? <LeaveDialog onStay={blocker.reset} onLeave={blocker.proceed} /> : null;
}

export type Unsaved = {
  dirty: boolean;
  setDirty: (dirty: boolean) => void;
  /** Does it at once, or after a question when the open form has changes. */
  leave: (action: () => void) => void;
  /** Goes somewhere on the page. */
  question: React.ReactNode;
};

/** For a page with a form beside its list: everything that would close the form goes through `leave`.
 * `alsoDirty`: another form of the page has changes (the router takes only one guard at a time). */
export function useUnsaved(alsoDirty = false): Unsaved {
  const [dirty, setDirty] = useState(false);
  const [waiting, setWaiting] = useState<{ action: () => void } | null>(null);
  const guard = useLeaveGuard(dirty || alsoDirty);
  const leave = useCallback(
    (action: () => void) => {
      if (dirty) setWaiting({ action });
      else action();
    },
    [dirty],
  );
  const question = waiting ? (
    <LeaveDialog
      onStay={() => setWaiting(null)}
      onLeave={() => {
        setWaiting(null);
        waiting.action();
      }}
    />
  ) : (
    guard
  );
  return { dirty, setDirty, leave, question };
}

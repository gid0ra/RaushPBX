import { useMutation } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, apiPost } from "../api/client";
import { btn, Dialog, inputClass } from "./Dialog";
import { describedBy, ErrorAlert, Field } from "./Form";

const ERRORS = ["auth.wrong_password", "auth.too_many_attempts"];
type Waiting = { go: () => void; stop: () => void };

/**
 * For dangerous changes. `confirmed(change)` runs the change; when the API wants the user's password
 * first, it is asked for (`question`, to be shown on the page) and the change runs again.
 */
export function useConfirmed(): { confirmed: <T>(change: () => Promise<T>) => Promise<T>; question: ReactNode } {
  const [waiting, setWaiting] = useState<Waiting | null>(null);

  async function confirmed<T>(change: () => Promise<T>): Promise<T> {
    try {
      return await change();
    } catch (error) {
      if (!(error instanceof ApiError && error.code === "auth.confirm_password")) throw error;
      await new Promise<void>((resolve, reject) => setWaiting({ go: resolve, stop: () => reject(error) }));
      return change();
    }
  }

  const question = waiting && (
    <ConfirmPassword
      onDone={() => {
        setWaiting(null);
        waiting.go();
      }}
      onClose={() => {
        setWaiting(null);
        waiting.stop();
      }}
    />
  );
  return { confirmed, question };
}

function ConfirmPassword({ onDone, onClose }: { onDone: () => void; onClose: () => void }) {
  const { t } = useTranslation();
  const [password, setPassword] = useState("");
  const [tried, setTried] = useState(false);
  const confirm = useMutation({ mutationFn: () => apiPost<void>("/auth/confirm", { password }), onSuccess: onDone });
  const error = tried && !password ? "password.currentNeeded" : undefined;

  const aria = describedBy("confirm-password", error);

  // It can lie over another dialog: Escape closes only this one.
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  }, [onClose]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      close.current();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  return (
    <Dialog title={t("confirm.title")} onClose={onClose}>
      <form
        noValidate
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setTried(true);
          if (password && !confirm.isPending) confirm.mutate();
        }}
      >
        <p>{t("confirm.text")}</p>
        {confirm.isError && <ErrorAlert error={confirm.error} known={ERRORS} />}
        <Field id="confirm-password" label={t("confirm.password")} error={error}>
          <input
            id="confirm-password"
            type="password"
            dir="ltr"
            autoComplete="current-password"
            className={inputClass}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            {...aria}
          />
        </Field>
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className={btn.secondary} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="submit" className={btn.primary} disabled={confirm.isPending}>
            {t("confirm.go")}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

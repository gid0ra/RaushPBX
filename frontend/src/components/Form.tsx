import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../api/client";

/** A labelled form field with a translated error or help line under it. */
export function Field({
  id,
  label,
  error,
  help,
  children,
}: {
  id: string;
  label: string;
  /** Translation key of the error, when the field is invalid. */
  error?: string;
  help?: string;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      {children}
      {error ? (
        <span id={`${id}-error`} className="text-sm text-bad">
          {t(error)}
        </span>
      ) : help ? (
        <span id={`${id}-help`} className="text-sm text-muted">
          {help}
        </span>
      ) : null}
    </div>
  );
}

/** aria attributes that tie an input to the Field's error or help line. */
export function describedBy(id: string, error?: string, help?: string | boolean) {
  return {
    "aria-invalid": !!error,
    "aria-describedby": error ? `${id}-error` : help ? `${id}-help` : undefined,
  };
}

export function ErrorAlert({ error, known }: { error: unknown; known: readonly string[] }) {
  const { t } = useTranslation();
  return (
    <p role="alert" className={note.bad}>
      {t(errorKey(error, known))}
    </p>
  );
}

export function EmptyNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-dashed border-ctl p-6 text-center text-muted">
      {children}
    </p>
  );
}

/** A box on the page; add the padding inside and the layout. */
export const card = "rounded-lg border border-line bg-panel";

/** Messages: a soft fill in the colour of the state. `ask` also has a border: it wants an answer. */
export const note = {
  good: "rounded-md bg-good-soft p-3 text-on-good-soft",
  warn: "rounded-md bg-warn-soft p-3 text-on-warn-soft",
  bad: "rounded-md bg-bad-soft p-3 text-on-bad-soft",
  info: "rounded-md bg-info-soft p-3 text-on-info-soft",
  ask: "rounded-md border border-warn bg-warn-soft p-3 text-on-warn-soft",
};

/** The coloured dot before a state; the state is always written next to it. */
export function Dot({ className }: { className: string }) {
  return <span aria-hidden="true" className={`inline-block size-2.5 shrink-0 rounded-full ${className}`} />;
}

export const tableWrap = `overflow-x-auto ${card}`;
export const theadClass = "bg-canvas text-ink2";
export const rowClass = "border-t border-line";

/** Numbers and SIP values on a line of their own: they read left to right, also in Persian, and
 * stay on the side where the page starts. */
export function Ltr({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <span className={`block ${className}`}>
      <bdi dir="ltr">{children}</bdi>
    </span>
  );
}

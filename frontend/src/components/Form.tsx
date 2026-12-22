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
        <span id={`${id}-error`} className="text-sm text-red-700 dark:text-red-400">
          {t(error)}
        </span>
      ) : help ? (
        <span id={`${id}-help`} className="text-sm text-slate-500">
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
    <p role="alert" className="rounded-md bg-red-100 p-3 text-red-900 dark:bg-red-900/40 dark:text-red-100">
      {t(errorKey(error, known))}
    </p>
  );
}

export function EmptyNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-slate-500 dark:border-slate-600">
      {children}
    </p>
  );
}

export const tableWrap =
  "overflow-x-auto rounded-lg border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800";
export const theadClass = "bg-slate-50 text-slate-600 dark:bg-slate-900 dark:text-slate-300";
export const rowClass = "border-t border-slate-200 dark:border-slate-700";

/** Numbers and SIP values read left to right, also in Persian. */
export function Ltr({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <span dir="ltr" className={`block text-start ${className}`}>
      {children}
    </span>
  );
}

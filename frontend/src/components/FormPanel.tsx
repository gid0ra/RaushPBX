import { type FormEvent, type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { btn } from "./Dialog";
import { card } from "./Form";
import type { Unsaved } from "./Unsaved";

/** A list with something beside it; on a small screen that lies over the page. Columns of the list
 * with the class `extra` make room for it. */
export function Beside({ panel, children }: { panel: ReactNode; children: ReactNode }) {
  return (
    <div className={`flex items-start gap-4 ${panel ? "has-panel" : ""}`}>
      <div className="min-w-0 flex-1 space-y-4">{children}</div>
      {panel}
    </div>
  );
}

/** Over the page on a small screen. */
export const overPage =
  "max-xl:fixed max-xl:inset-y-0 max-xl:end-0 max-xl:z-40 max-xl:w-full max-xl:rounded-none max-xl:shadow-xl";

/** Pixels around the panel, and its least height. */
const EDGE = 16;
const LEAST = 360;

/**
 * The form of one item beside its list. The title and the save bar are always in sight; only the
 * fields between them scroll. Not modal: the list stays usable, and `unsaved` asks before changes
 * are lost.
 */
export function FormPanel({
  title,
  initial,
  sub,
  values,
  unsaved,
  saving,
  onSubmit,
  onClose,
  head,
  footer,
  children,
}: {
  title: string;
  /** One letter for the tile before the title. */
  initial?: string;
  sub?: ReactNode;
  /** Everything the form would save: with a change in it the form is not saved. */
  values: unknown;
  unsaved: Unsaved;
  saving: boolean;
  onSubmit: () => void;
  onClose: () => void;
  /** Always in sight under the title, such as the steps of a form. */
  head?: ReactNode;
  /** Buttons of a form that is not simply saved, in place of Cancel and Save. */
  footer?: ReactNode;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const now = JSON.stringify(values);
  const [before] = useState(now);
  const { dirty, setDirty, leave } = unsaved;
  useEffect(() => setDirty(now !== before), [now, before, setDirty]);
  useEffect(() => () => setDirty(false), [setDirty]);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("input, select, textarea")?.focus();
    return () => previous?.focus?.();
  }, []);

  // From where the panel stands to the end of the window, so that the save bar is always in sight.
  useLayoutEffect(() => {
    const fit = () => {
      const top = Math.max(EDGE, ref.current?.parentElement?.getBoundingClientRect().top ?? 0);
      ref.current?.style.setProperty("--fit", `${Math.max(LEAST, window.innerHeight - top - EDGE)}px`);
    };
    fit();
    window.addEventListener("scroll", fit, { passive: true });
    window.addEventListener("resize", fit);
    return () => {
      window.removeEventListener("scroll", fit);
      window.removeEventListener("resize", fit);
    };
  }, []);

  return (
    <div
      ref={ref}
      role="dialog"
      aria-labelledby={titleId}
      data-testid="form-panel"
      onKeyDown={(e) => {
        // A question over the form has its own Escape.
        if (e.key === "Escape" && !(e.target as Element).closest("[aria-modal]")) leave(onClose);
      }}
      className={`${card} @container flex w-125 shrink-0 flex-col xl:sticky xl:top-4 xl:max-h-(--fit) max-xl:max-w-xl ${overPage}`}
    >
      <div className="flex items-center gap-3 px-5 pt-5 pb-3">
        {initial && (
          <span
            aria-hidden="true"
            className="flex size-12 shrink-0 items-center justify-center rounded-lg bg-good-soft text-lg font-bold text-on-good-soft"
          >
            {initial}
          </span>
        )}
        <div className="me-auto min-w-0">
          <h2 id={titleId} className="text-lg leading-snug font-bold">
            {title}
          </h2>
          {sub && <div className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-muted">{sub}</div>}
        </div>
        <button
          type="button"
          onClick={() => leave(onClose)}
          aria-label={t("common.close")}
          className="flex size-11 shrink-0 items-center justify-center rounded-full text-xl leading-none text-muted hover:bg-key"
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>
      {head && <div className="px-5 pb-3">{head}</div>}
      <form
        noValidate
        className="flex min-h-0 flex-1 flex-col"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          onSubmit();
        }}
      >
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 pt-1 pb-4">{children}</div>
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line px-5 py-3">
          {footer ?? (
            <>
              <p role="status" className="me-auto text-[0.8125rem] text-warn">
                {dirty && t("unsaved.short")}
              </p>
              <button type="button" onClick={onClose} className={btn.secondary}>
                {t("common.cancel")}
              </button>
              <button type="submit" disabled={saving} className={btn.primary}>
                {saving ? t("common.saving") : t("common.save")}
              </button>
            </>
          )}
        </div>
      </form>
    </div>
  );
}

/** Fields side by side where there is room; `wide` on a child's wrapper takes the whole row. */
export const fields = "grid items-start gap-x-4 gap-y-3 @md:grid-cols-2";
export const wide = "@md:col-span-2";

/** Fields that belong together, under a small title. */
export function FormGroup({
  title,
  describedBy,
  children,
}: {
  title: string;
  /** Id of a help or error line that belongs to the whole group. */
  describedBy?: string;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id} aria-describedby={describedBy} className="space-y-3 border-t border-line pt-3">
      <h3 id={id} className="text-[0.8125rem] font-semibold text-accent">
        {title}
      </h3>
      {children}
    </div>
  );
}

/** On or off, with at most one short sentence under the name. */
export function Switch({
  id,
  label,
  help,
  checked,
  disabled,
  onChange,
}: {
  id: string;
  label: string;
  help?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <div className="flex min-h-11 items-center gap-4">
      <div className="me-auto min-w-0">
        <label htmlFor={id} className="block cursor-pointer font-medium">
          {label}
        </label>
        {help && (
          <span id={`${id}-help`} className="block text-[0.8125rem] text-muted">
            {help}
          </span>
        )}
      </div>
      <input
        id={id}
        type="checkbox"
        role="switch"
        className="switch"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        aria-describedby={help ? `${id}-help` : undefined}
      />
    </div>
  );
}

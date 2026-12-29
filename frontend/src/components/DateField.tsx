import { type ComponentProps, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { localDay } from "../api/callRecords";
import { addDays, addMonths, fromShamsi, monthLength, parseShamsi, toShamsi, weekday } from "../shamsi";
import { inputClass } from "./Dialog";
import { Icon } from "./Icon";

type Props = {
  id: string;
  /** YYYY-MM-DD, or empty. */
  value: string;
  onChange: (iso: string) => void;
} & Pick<ComponentProps<"input">, "aria-describedby" | "aria-invalid">;

/** A date in the calendar of the language: Shamsi in Persian, otherwise the browser's own field. */
export function DateField({ value, onChange, ...rest }: Props) {
  const { i18n } = useTranslation();
  if (i18n.language === "fa") return <ShamsiField value={value} onChange={onChange} {...rest} />;
  return <input type="date" className={inputClass} value={value} onChange={(e) => onChange(e.target.value)} {...rest} />;
}

const LOCALE = "fa-IR-u-ca-persian";
const text = (options: Intl.DateTimeFormatOptions) => {
  const f = new Intl.DateTimeFormat(LOCALE, { ...options, timeZone: "UTC" });
  return (iso: string) => f.format(new Date(`${iso}T00:00:00Z`));
};
const shortDate = text({ year: "numeric", month: "2-digit", day: "2-digit" });
const dayName = text({ weekday: "long" });
const dayInitial = text({ weekday: "narrow" });
const dayNumber = text({ day: "numeric" });
const monthName = text({ month: "long" });
const yearNumber = text({ year: "numeric" });
// Put together here: the order of a full date from Intl is not the one people read.
const monthTitle = (iso: string) => `${monthName(iso)} ${yearNumber(iso)}`;
const fullDate = (iso: string) => `${dayName(iso)} ${dayNumber(iso)} ${monthTitle(iso)}`;

/** Type a date (1405/10/8) or choose it from the calendar. */
function ShamsiField({ value, onChange, ...rest }: Props) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const shown = value ? shortDate(value) : "";

  function type(text: string) {
    setDraft(text);
    const iso = text.trim() ? parseShamsi(text) : "";
    if (iso !== null && iso !== value) onChange(iso);
  }
  function close() {
    setOpen(false);
    button.current?.focus();
  }

  return (
    <div
      className="relative"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(e) => {
        // Escape closes the calendar only, not the dialog around it.
        if (e.key !== "Escape" || !open) return;
        e.stopPropagation();
        close();
      }}
    >
      <input
        {...rest}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        dir="ltr"
        placeholder={t("date.example")}
        className={`${inputClass} pl-12 text-right`}
        value={draft ?? shown}
        onChange={(e) => type(e.target.value)}
        // What is not a date goes back to the last one.
        onBlur={() => setDraft(null)}
      />
      <button
        ref={button}
        type="button"
        aria-label={t("date.open")}
        aria-expanded={open}
        className="absolute bottom-0 left-0 flex h-11 w-11 items-center justify-center rounded-md text-ink2 hover:bg-key"
        onClick={() => setOpen(!open)}
      >
        <Icon path="M4 6h16v14H4zM4 10h16M8 3v4M16 3v4" />
      </button>
      {open && (
        <Calendar
          value={value}
          onChoose={(iso) => {
            setDraft(null);
            onChange(iso);
            close();
          }}
        />
      )}
    </div>
  );
}

function Calendar({ value, onChoose }: { value: string; onChoose: (iso: string) => void }) {
  const { t } = useTranslation();
  const today = localDay(new Date());
  const [at, setAt] = useState(value || today);
  const chosen = useRef<HTMLButtonElement>(null);
  // Only the keyboard and opening move the focus to a day; the month buttons keep it.
  const follow = useRef(true);
  useEffect(() => {
    if (follow.current) chosen.current?.focus();
  }, [at]);

  const day = toShamsi(at);
  if (!day) return null;
  const first = fromShamsi({ ...day, day: 1 }) ?? at;
  const days = Array.from({ length: monthLength(day.year, day.month) }, (_, i) => addDays(first, i));
  const move = (iso: string | null, focus: boolean) => {
    follow.current = focus;
    if (iso) setAt(iso);
  };
  const byMonths = (n: number, focus: boolean) => move(fromShamsi(addMonths(day, n)), focus);

  function onKeyDown(e: KeyboardEvent) {
    // Right to left: the next day is on the left.
    const step = { ArrowLeft: 1, ArrowRight: -1, ArrowDown: 7, ArrowUp: -7 }[e.key];
    if (step) move(addDays(at, step), true);
    else if (e.key === "PageUp") byMonths(e.shiftKey ? -12 : -1, true);
    else if (e.key === "PageDown") byMonths(e.shiftKey ? 12 : 1, true);
    else if (e.key === "Home") move(days[0], true);
    else if (e.key === "End") move(days[days.length - 1], true);
    else return;
    e.preventDefault();
  }

  const arrow = "flex h-11 w-11 items-center justify-center rounded-md hover:bg-key";
  return (
    <div
      role="dialog"
      aria-label={t("date.calendar")}
      className="absolute start-0 top-full z-30 mt-1 w-80 max-w-[calc(100vw-2rem)] rounded-lg border border-line bg-panel p-2 shadow-xl"
    >
      <div className="flex items-center justify-between">
        <button type="button" className={arrow} aria-label={t("date.previousMonth")} onClick={() => byMonths(-1, false)}>
          <Icon path="M9 5l7 7-7 7" />
        </button>
        <span aria-live="polite" className="font-semibold">
          {monthTitle(at)}
        </span>
        <button type="button" className={arrow} aria-label={t("date.nextMonth")} onClick={() => byMonths(1, false)}>
          <Icon path="M15 5l-7 7 7 7" />
        </button>
      </div>
      <div className="grid grid-cols-7 text-center" onKeyDown={onKeyDown}>
        {Array.from({ length: 7 }, (_, i) => addDays(first, i - weekday(first))).map((iso) => (
          <span key={iso} aria-hidden="true" className="py-1 text-xs text-muted">
            {dayInitial(iso)}
          </span>
        ))}
        {days.map((iso, i) => (
          <button
            key={iso}
            ref={iso === at ? chosen : undefined}
            type="button"
            tabIndex={iso === at ? 0 : -1}
            aria-label={fullDate(iso)}
            aria-pressed={iso === value}
            aria-current={iso === today ? "date" : undefined}
            style={i === 0 ? { gridColumnStart: weekday(first) + 1 } : undefined}
            className={`h-10 rounded-md ${
              iso === value
                ? "bg-accent font-semibold text-on-accent"
                : iso === today
                  ? "font-semibold text-link ring-1 ring-inset ring-ctl hover:bg-key"
                  : "hover:bg-key"
            }`}
            onClick={() => onChoose(iso)}
          >
            {dayNumber(iso)}
          </button>
        ))}
      </div>
    </div>
  );
}

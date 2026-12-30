import { useId } from "react";

import { Icon } from "./Icon";

/** A few choices side by side, one of them chosen. Radio buttons, so Tab enters the group once and
 * the arrow keys change the choice. */
export function Segments<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string; icon?: string; lang?: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  const name = useId();
  return (
    <div role="radiogroup" aria-label={label} className="flex gap-1 rounded-lg bg-key p-1">
      {options.map((o) => (
        <label
          key={o.value}
          lang={o.lang}
          className={`relative flex min-h-10 min-w-14 flex-auto cursor-pointer items-center justify-center gap-1 rounded-md px-1 text-[0.8125rem] whitespace-nowrap lg:min-h-9 ${
            o.value === value ? "bg-panel font-semibold text-ink" : "text-muted hover:text-ink"
          }`}
        >
          <input
            type="radio"
            name={name}
            value={o.value}
            checked={o.value === value}
            onChange={() => onChange(o.value)}
            className="absolute inset-0 cursor-pointer appearance-none rounded-md"
          />
          {o.icon && <Icon path={o.icon} size={16} />}
          {o.label}
        </label>
      ))}
    </div>
  );
}

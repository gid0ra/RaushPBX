/** A line icon next to a text; the text says what it is. */
export function Icon({ path, size = 18 }: { path: string; size?: number }) {
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="shrink-0"
    >
      <path d={path} />
    </svg>
  );
}

export function Brand({ name }: { name: string }) {
  return (
    <span className="flex items-center gap-2.5">
      <svg aria-hidden="true" width="26" height="26" viewBox="0 0 26 26" fill="none" className="shrink-0 stroke-accent" strokeWidth="2.4" strokeLinecap="round">
        <path d="M4 9v8M10 4v18M16 8v10M22 11v4" />
      </svg>
      <span dir="ltr" className="text-lg font-bold">
        {name}
      </span>
    </span>
  );
}

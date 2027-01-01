import { useId } from "react";

/** The logo: an R out of a sound wave. Three bars for small sizes, five from this size on. */
const MARK_FROM = 64;
const ICON = {
  wave: "M12 47V81M34 26V102M58 14V114",
  width: 13,
  letter: "M58 7.5H84A30 30 0 0 1 97 64.5L124 120H100L76 69V49H83A10.5 10.5 0 0 0 83 28H58Z",
};
const MARK = {
  wave: "M8 55V73M22 42V86M36 27V101M50 10V118M66 44V56M66 72V110",
  width: 8.5,
  letter: "M66 14H86A28 28 0 0 1 97 67.5L122 114H100L77 70V52H86A10 10 0 0 0 86 32H66Z",
};

/** Decoration: the name stands beside it, or is the title of the page. `white` is for the menu. */
export function Logo({ size, white = false }: { size: number; white?: boolean }) {
  // Two copies on one page must not share the id of their gradient.
  const id = useId();
  const { wave, width, letter } = size < MARK_FROM ? ICON : MARK;
  const colour = white ? "logo-white" : "logo";
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 128 128" className="shrink-0">
      <defs>
        <linearGradient id={id} gradientUnits="userSpaceOnUse" x1="0" y1="8" x2="0" y2="120">
          <stop offset="0" style={{ stopColor: `var(--rp-${colour}1)` }} />
          <stop offset="1" style={{ stopColor: `var(--rp-${colour}2)` }} />
        </linearGradient>
      </defs>
      <path d={wave} fill="none" stroke={`url(#${id})`} strokeWidth={width} strokeLinecap="round" />
      <path d={letter} fill={`url(#${id})`} />
    </svg>
  );
}

/** The name as text: "Raush" bold, "PBX" regular, always from left to right. */
export function BrandName({ name, className = "" }: { name: string; className?: string }) {
  const [bold, regular = ""] = name.split(/(?=PBX$)/);
  return (
    <span dir="ltr" className={`font-brand ${className}`}>
      <span className="font-bold">{bold}</span>
      {regular}
    </span>
  );
}

/** At the top of the sign-in and the first setup. */
export function BrandHead({ name }: { name: string }) {
  return (
    <p className="mb-5 flex items-center gap-3">
      <Logo size={72} />
      <BrandName name={name} className="text-3xl" />
    </p>
  );
}

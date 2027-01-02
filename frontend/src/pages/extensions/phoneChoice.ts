import type { Phone, Vendor } from "../../api/phones";

/** What the form for a new extension offers as its phone. */
export type PhoneChoice =
  | { kind: "later" }
  | { kind: "softphone" }
  | { kind: "listed"; phone: Phone }
  /** `model` is set for the models named in the list; for the others it can be typed. */
  | { kind: "new"; vendor: Vendor; model: string | null };

/** Models with a name of their own in the list: each was tried with its settings file. */
export const NAMED: { vendor: Vendor; model: string }[] = [
  { vendor: "grandstream", model: "GXP1625" },
  { vendor: "cisco-79xx", model: "7940" },
];

const SEPARATOR = ":";

/** The choice behind the value of an option. */
export function phoneChoice(value: string, listed: Phone[]): PhoneChoice {
  const [kind, which = "", model] = value.split(SEPARATOR);
  if (kind === "softphone") return { kind };
  if (kind === "new") return { kind, vendor: which as Vendor, model: model ?? null };
  const phone = kind === "listed" && listed.find((p) => p.mac === which);
  return phone ? { kind: "listed", phone } : { kind: "later" };
}

export const optionValue = (...parts: string[]) => parts.join(SEPARATOR);

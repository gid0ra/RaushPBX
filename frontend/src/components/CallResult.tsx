import { useTranslation } from "react-i18next";

import type { CallResult as Result } from "../api/callRecords";
import { Pill, type Tone } from "./Form";

const TONE: Record<Result, Tone> = {
  answered: "good",
  "no-answer": "warn",
  busy: "warn",
  failed: "bad",
  voicemail: "info",
  service: "off",
  unknown: "off",
  denied: "bad",
  limit: "bad",
  "no-route": "bad",
  invalid: "bad",
};

export function CallResult({ result }: { result: Result }) {
  const { t } = useTranslation();
  return <Pill tone={TONE[result]}>{t(`calls.result.${result}`)}</Pill>;
}

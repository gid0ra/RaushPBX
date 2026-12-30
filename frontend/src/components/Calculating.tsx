import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, errorKey } from "../api/client";
import { btn } from "./Dialog";
import { note } from "./Form";

/** A short wait needs no words. */
const PATIENCE_MS = 1_000;

function useLong(busy: boolean): boolean {
  const [long, setLong] = useState(false);
  useEffect(() => {
    if (!busy) return;
    const id = setTimeout(() => setLong(true), PATIENCE_MS);
    return () => {
      clearTimeout(id);
      setLong(false);
    };
  }, [busy]);
  return busy && long;
}

const Wheel = () => (
  <span
    aria-hidden="true"
    className="size-5 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent"
  />
);

/** Says "Calculating…" when an answer about many calls takes longer than a moment. */
export function Calculating({ busy }: { busy: boolean }) {
  const { t } = useTranslation();
  const long = useLong(busy);
  // The region is always there, so that a screen reader hears the change.
  return (
    <div role="status" data-testid="calculating" className="print:hidden">
      {long && (
        <p className={`${note.info} flex items-center gap-3`}>
          <Wheel />
          {t("reports.calculating")}
        </p>
      )}
    </div>
  );
}

/** A file the server has to work out first: the button says so until the download begins. */
export function DownloadButton({ url, name, label }: { url: string; name: string; label: string }) {
  const { t } = useTranslation();
  const [state, setState] = useState<"ready" | "busy" | "failed">("ready");
  const [problem, setProblem] = useState("errors.unknown");
  const long = useLong(state === "busy");

  async function download() {
    setState("busy");
    try {
      const file = URL.createObjectURL(await fetchFile(url));
      const link = document.createElement("a");
      link.href = file;
      link.download = name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(file), 60_000);
      setState("ready");
    } catch (e) {
      setProblem(errorKey(e, DOWNLOAD_ERRORS));
      setState("failed");
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 print:hidden">
      {state === "failed" && (
        <span role="alert" className="text-sm text-bad">
          {t(problem)}
        </span>
      )}
      <button
        type="button"
        className={`${btn.secondary} inline-flex items-center gap-2`}
        disabled={state === "busy"}
        onClick={() => void download()}
      >
        {long && <Wheel />}
        {long ? t("reports.calculatingFile") : label}
      </button>
    </div>
  );
}

const DOWNLOAD_ERRORS = ["report.busy", "report.too_slow", "auth.forbidden"] as const;

async function fetchFile(url: string): Promise<Blob> {
  let resp: Response;
  try {
    resp = await fetch(url, { credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "network", "network error");
  }
  if (!resp.ok) {
    const body = (await resp.json().catch(() => null)) as { error?: { code?: string } } | null;
    throw new ApiError(resp.status, body?.error?.code ?? "unknown", "");
  }
  return resp.blob();
}

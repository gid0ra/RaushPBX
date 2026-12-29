import { useState } from "react";
import { useTranslation } from "react-i18next";

import { btn } from "./Dialog";

/** Shows a SIP password with a copy button. */
export function SecretView({ password }: { password: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(password);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <code
        dir="ltr"
        data-testid="secret"
        className="rounded bg-key px-3 py-2 font-mono select-all"
      >
        {password}
      </code>
      <button type="button" onClick={copy} className={btn.small}>
        {copied ? t("common.copied") : t("common.copy")}
      </button>
    </div>
  );
}

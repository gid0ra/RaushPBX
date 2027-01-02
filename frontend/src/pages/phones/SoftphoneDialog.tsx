import { useMutation } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import type { ExtensionName } from "../../api/names";
import { PHONE_ERRORS, phonesApi } from "../../api/phones";
import { btn, Dialog, inputClass } from "../../components/Dialog";
import { Field } from "../../components/Form";

const pad2 = (n: number) => (n < 10 ? `0${n}` : `${n}`);

/** One-time setup link and QR code for a softphone app (admin). The link works once, for a
 * few minutes, on the phone network only; the QR code holds the link, not the password. */
export function SoftphoneDialog({
  extensions,
  top,
  onClose,
}: {
  extensions: Pick<ExtensionName, "number" | "display_name">[];
  top?: ReactNode;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [number, setNumber] = useState(extensions[0]?.number ?? "");
  const [until, setUntil] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const make = useMutation({
    mutationFn: (n: string) => phonesApi.softphoneLink(n),
    onSuccess: (data) => {
      setNow(Date.now());
      setUntil(Date.now() + data.expires_in * 1000);
    },
  });
  const link = make.data;
  const left = Math.max(0, Math.round((until - now) / 1000));

  useEffect(() => {
    if (!until) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [until]);

  const choices = extensions.map((x) => ({ value: x.number, text: `${x.number} · ${x.display_name}` }));
  const expired = link && left === 0;

  return (
    <Dialog
      title={t("phones.softphoneTitle")}
      onClose={onClose}
      footer={
        <button type="button" onClick={onClose} className={btn.primary}>
          {t("common.done")}
        </button>
      }
    >
      <div className="space-y-4">
        {top}
        <p className="text-sm text-ink2">{t("phones.softphoneHelp")}</p>
        <Field id="softphone-extension" label={t("phones.field.extension")}>
          <select
            id="softphone-extension"
            className={inputClass}
            value={number}
            onChange={(e) => {
              setNumber(e.target.value);
              make.reset();
            }}
          >
            {choices.map((x) => (
              <option key={x.value} value={x.value}>
                {x.text}
              </option>
            ))}
          </select>
        </Field>
        <button type="button" className={btn.secondary} disabled={!number || make.isPending} onClick={() => make.mutate(number)}>
          {t(link ? "phones.softphoneAgain" : "phones.softphoneMake")}
        </button>
        {make.isError && (
          <p role="alert" className="text-bad">
            {t(errorKey(make.error, PHONE_ERRORS))}
          </p>
        )}
        {link && !expired && (
          <div className="space-y-2" data-testid="softphone-link">
            <img src={link.qr} alt={t("phones.softphoneQr")} className="mx-auto h-56 w-56 bg-paper" />
            <p dir="ltr" className="break-all text-center font-mono text-xs">
              {link.url}
            </p>
            <p className="text-center text-sm" role="status">
              {t("phones.softphoneExpires", { minutes: Math.floor(left / 60), seconds: pad2(left % 60) })}
            </p>
            <p className="text-sm text-ink2">
              {t("phones.softphoneManual", { server: link.server, port: link.port, username: link.username })}
            </p>
          </div>
        )}
        {expired && <p role="status">{t("phones.softphoneExpired")}</p>}
      </div>
    </Dialog>
  );
}

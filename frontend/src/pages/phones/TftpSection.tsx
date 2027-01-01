import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { extensionsApi } from "../../api/extensions";
import { extensionsOf, type Phone, PHONE_ERRORS, phonesApi, type TftpState } from "../../api/phones";
import { useAuth } from "../../auth";
import { btn } from "../../components/Dialog";
import { Spinner } from "../../components/Spinner";
import { note } from "../../components/Form";
import { formatTime } from "../../format";

/** Older Cisco firmware is known to refuse long SIP passwords. */
const SHORT_PASSWORD = 12;
const SHORT_TIME = { dateStyle: "short", timeStyle: "short" } as const;
const UNKNOWN = "?";
const OPEN_BOX = "border border-warn bg-warn-soft";
const CLOSED_BOX = "bg-key";

function clock(seconds: number) {
  return { minutes: Math.floor(seconds / 60), seconds: String(seconds % 60).padStart(2, "0") };
}

/** Cisco 79xx over TFTP (admin): open the phone's own file for 15 minutes (it closes earlier
 * when the extension registers), and how to point the phone at the PBX. `brief`: only the file, for
 * a phone that is set up already. */
export function TftpSection({ phone, brief = false }: { phone: Phone; brief?: boolean }) {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const key = ["phone-tftp", phone.mac];
  const [until, setUntil] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [confirmShort, setConfirmShort] = useState(false);
  const state = useQuery({
    queryKey: key,
    queryFn: async () => {
      const data = await phonesApi.tftp(phone.mac);
      setUntil(data.open && data.expires_in ? Date.now() + data.expires_in * 1000 : null);
      return data;
    },
    gcTime: 0,
    // While open, watch for the phone's fetch and its registration (which closes the file).
    refetchInterval: (query) => (query.state.data?.open ? 5000 : false),
  });
  useEffect(() => {
    if (until === null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [until]);

  const apply = (data: TftpState | null) => {
    if (data) {
      queryClient.setQueryData(key, data);
      setUntil(data.open && data.expires_in ? Date.now() + data.expires_in * 1000 : null);
    } else {
      void queryClient.invalidateQueries({ queryKey: key });
      setUntil(null);
    }
  };
  const open = useMutation({ mutationFn: () => phonesApi.openTftp(phone.mac), onSuccess: apply });
  const close = useMutation({
    mutationFn: () => phonesApi.closeTftp(phone.mac).then(() => null),
    onSuccess: apply,
  });
  const shorten = useMutation({
    mutationFn: (extension: string) => extensionsApi.regenerate(extension, SHORT_PASSWORD),
    onSuccess: () => {
      setConfirmShort(false);
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });

  const data = state.data;
  // The first extension of the phone with a long password; after it the next one.
  const long = extensionsOf(phone).find((n) => (data?.password_lengths[n] ?? 0) > SHORT_PASSWORD);
  const error = state.error ?? open.error ?? close.error ?? shorten.error;
  const left = until === null ? 0 : Math.max(0, Math.round((until - now) / 1000));
  const isOpen = !!data?.open && left > 0;
  const server = data?.server ?? UNKNOWN;

  return (
    <section className="space-y-3" aria-labelledby="phone-tftp-title">
      <h3 id="phone-tftp-title" className={brief ? "sr-only" : "font-semibold"}>
        {t("phones.tftp.title")}
      </h3>
      {error && (
        <p role="alert" className="text-bad">
          {t(errorKey(error, PHONE_ERRORS))}
        </p>
      )}
      {state.isPending && <Spinner />}
      {data && (
        <>
          {!brief && (
            <p className="text-sm text-ink2">
              {t(data.file_name.startsWith("SIP") ? "phones.tftp.help7940" : "phones.tftp.help", { server })}
            </p>
          )}
          <dl className={brief ? "hidden" : "grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm"}>
            <dt>{t("phones.tftp.server")}</dt>
            <dd dir="ltr" className="text-start font-mono" data-testid="tftp-server">
              {server}
            </dd>
            <dt>{t("phones.configFile")}</dt>
            <dd dir="ltr" className="text-start font-mono">
              {data.file_name}
            </dd>
          </dl>
          <div
            data-testid="tftp-state"
            className={`rounded-md p-3 text-sm ${isOpen ? OPEN_BOX : CLOSED_BOX} ${brief && !isOpen ? "hidden" : ""}`}
          >
            {isOpen ? (
              <>
                <p className="font-medium">
                  {t("phones.tftp.open", clock(left))}
                </p>
                <p>{t(data.registration_check ? "phones.tftp.closesOnRegister" : "phones.tftp.noRegisterCheck")}</p>
                {data.missing && data.missing.length > 0 && extensionsOf(phone).length > 1 && (
                  <p>{t("phones.tftp.missing", { numbers: data.missing.map((n) => `\u2066${n}\u2069`).join(" · ") })}</p>
                )}
                <p>
                  {data.fetched_at
                    ? t("phones.lastFetch", {
                        time: formatTime(data.fetched_at, i18n.language, SHORT_TIME),
                        ip: data.fetched_ip,
                      })
                    : t("phones.tftp.waiting")}
                </p>
              </>
            ) : (
              <p>{t("phones.tftp.closed")}</p>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={btn.small} disabled={open.isPending} onClick={() => open.mutate()}>
              {t(isOpen ? "phones.tftp.reopen" : "phones.tftp.openButton")}
            </button>
            {isOpen && can("phones.manage") && (
              <button type="button" className={btn.small} disabled={close.isPending} onClick={() => close.mutate()}>
                {t("phones.tftp.closeButton")}
              </button>
            )}
          </div>
          {long && can("extensions.secrets") && (
            <div className="space-y-2 text-sm">
              <p className="text-warn">
                {t("phones.tftp.longPassword", { extension: long, length: data.password_lengths[long], max: SHORT_PASSWORD })}
              </p>
              {confirmShort ? (
                <div className={`${note.ask} space-y-2`}>
                  <p>{t("phones.tftp.shortConfirm", { extension: long })}</p>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className={btn.danger}
                      disabled={shorten.isPending}
                      onClick={() => shorten.mutate(long)}
                    >
                      {t("phones.tftp.shortButton", { max: SHORT_PASSWORD })}
                    </button>
                    <button type="button" className={btn.secondary} onClick={() => setConfirmShort(false)}>
                      {t("common.cancel")}
                    </button>
                  </div>
                </div>
              ) : (
                <button type="button" className={btn.small} onClick={() => setConfirmShort(true)}>
                  {t("phones.tftp.shortButton", { max: SHORT_PASSWORD })}
                </button>
              )}
            </div>
          )}
          {!brief && <p className="text-sm text-ink2">{t("phones.tftp.firmwareHelp")}</p>}
        </>
      )}
    </section>
  );
}

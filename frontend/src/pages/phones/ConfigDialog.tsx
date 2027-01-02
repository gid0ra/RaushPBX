import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { isolatedMac, type Phone, PHONE_ERRORS, phonesApi } from "../../api/phones";
import { useAuth } from "../../auth";
import { btn, Dialog } from "../../components/Dialog";
import { Spinner } from "../../components/Spinner";
import { TftpSection } from "./TftpSection";
import { note } from "../../components/Form";
import { formatTime } from "../../format";
import { WebPasswordStatus } from "./WebPassword";

/** Setting up one phone (admin): its provisioning link, where to enter it, and the settings
 * file. Both hold or give the SIP password; the API audits every view. */
export function ConfigDialog({ phone, top, onClose }: { phone: Phone; top?: ReactNode; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState<"renew" | "revoke" | null>(null);
  const { can } = useAuth();
  const [showFile, setShowFile] = useState(false);
  // Cisco 79xx phones fetch over TFTP, not through a link.
  const tftp = phone.vendor === "cisco-79xx";
  const link = useQuery({
    queryKey: ["phone-link", phone.mac],
    queryFn: () => phonesApi.link(phone.mac),
    enabled: !tftp,
    gcTime: 0,
    staleTime: Infinity,
  });
  const config = useQuery({
    queryKey: ["phone-config", phone.mac],
    queryFn: () => phonesApi.config(phone.mac),
    enabled: showFile,
    gcTime: 0,
    staleTime: Infinity,
  });
  const change = useMutation({
    mutationFn: (kind: "renew" | "revoke") =>
      kind === "renew" ? phonesApi.renewLink(phone.mac) : phonesApi.revokeLink(phone.mac).then(() => null),
    onSuccess: (data) => {
      setConfirm(null);
      queryClient.setQueryData(["phone-link", phone.mac], data ?? { ...link.data, url: null, file_url: null });
      void queryClient.invalidateQueries({ queryKey: ["phones"] });
      void queryClient.removeQueries({ queryKey: ["phone-config", phone.mac] });
    },
  });
  const error = link.error ?? change.error ?? config.error;
  const data = link.data;
  const vendorUrl = data?.url && (phone.vendor === "cisco-mpp" ? `${data.url}$MA.xml` : data.url);

  return (
    <Dialog
      title={t("phones.configTitle", { mac: isolatedMac(phone.mac) })}
      onClose={onClose}
      wide
      footer={
        <button type="button" onClick={onClose} className={btn.primary}>
          {t("common.done")}
        </button>
      }
    >
      <div className="space-y-4">
        {top}
        {error && (
          <p role="alert" className="text-bad">
            {t(errorKey(error, PHONE_ERRORS))}
          </p>
        )}
        {tftp && <TftpSection phone={phone} />}
        {!tftp && link.isPending && <Spinner />}
        {!tftp && data && (
          <section className="space-y-2" aria-labelledby="phone-link-title">
            <h3 id="phone-link-title" className="font-semibold">
              {t("phones.link")}
            </h3>
            {vendorUrl ? (
              <>
                <p className="text-sm text-ink2">{t(`phones.linkHelp.${phone.vendor}`)}</p>
                <p
                  dir="ltr"
                  data-testid="phone-link"
                  className="break-all rounded-md bg-key p-2 text-start font-mono text-sm"
                >
                  {vendorUrl}
                </p>
                <p className="text-sm text-warn">{t("phones.linkSecret")}</p>
                <p className="text-sm">
                  {data.fetched_at
                    ? t("phones.lastFetch", {
                        time: formatTime(data.fetched_at, i18n.language, {
                          dateStyle: "short",
                          timeStyle: "short",
                        }),
                        ip: data.fetched_ip,
                      })
                    : t("phones.neverFetched")}
                </p>
              </>
            ) : (
              <p className="text-sm">{t("phones.noLink")}</p>
            )}
            {confirm ? (
              <div className={`${note.ask} space-y-2`}>
                <p>{t(confirm === "renew" ? "phones.renewConfirm" : "phones.revokeConfirm")}</p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className={btn.danger}
                    disabled={change.isPending}
                    onClick={() => change.mutate(confirm)}
                  >
                    {t(confirm === "renew" ? "phones.renew" : "phones.revoke")}
                  </button>
                  <button type="button" className={btn.secondary} onClick={() => setConfirm(null)}>
                    {t("common.cancel")}
                  </button>
                </div>
              </div>
            ) : (
              <div className="flex gap-2">
                <button
                  type="button"
                  className={btn.small}
                  onClick={() => (vendorUrl ? setConfirm("renew") : change.mutate("renew"))}
                >
                  {t(vendorUrl ? "phones.renew" : "phones.makeLink")}
                </button>
                {vendorUrl && can("phones.manage") && (
                  <button type="button" className={btn.small} onClick={() => setConfirm("revoke")}>
                    {t("phones.revoke")}
                  </button>
                )}
              </div>
            )}
          </section>
        )}
        {phone.web_password && (
          <section className="space-y-1" aria-labelledby="phone-web-title">
            <h3 id="phone-web-title" className="font-semibold">
              {t("phones.web.title")}
            </h3>
            <WebPasswordStatus state={phone.web_password} vendor={phone.vendor} />
          </section>
        )}
        <section className="space-y-2">
          <button type="button" className={btn.small} aria-expanded={showFile} onClick={() => setShowFile((v) => !v)}>
            {t(showFile ? "phones.hideFile" : "phones.showFile")}
          </button>
          {showFile && config.isPending && <Spinner />}
          {showFile && config.data && (
            <>
              <p className="text-sm">
                {t("phones.configFile")}{" "}
                <span dir="ltr" className="font-mono">
                  {config.data.file_name}
                </span>
              </p>
              {config.data.web_password_hidden && <p className="text-sm">{t("phones.web.hidden")}</p>}
              <pre
                dir="ltr"
                data-testid="phone-config"
                className="max-h-96 overflow-auto rounded-md bg-key p-3 text-start text-xs"
              >
                {config.data.content}
              </pre>
            </>
          )}
        </section>
      </div>
    </Dialog>
  );
}

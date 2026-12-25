import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { errorKey } from "../../api/client";
import { formatMac, PHONE_ERRORS, phonesApi } from "../../api/phones";
import { btn, Dialog } from "../../components/Dialog";
import { Spinner } from "../../components/Spinner";

/** The settings file RaushPBX makes for one phone (admin). It holds the SIP password; the API
 * audits every view. */
export function ConfigDialog({ mac, onClose }: { mac: string; onClose: () => void }) {
  const { t } = useTranslation();
  const config = useQuery({
    queryKey: ["phone-config", mac],
    queryFn: () => phonesApi.config(mac),
    gcTime: 0,
    staleTime: Infinity,
  });

  return (
    <Dialog
      title={t("phones.configTitle", { mac: formatMac(mac) })}
      onClose={onClose}
      wide
      footer={
        <button type="button" onClick={onClose} className={btn.primary}>
          {t("common.done")}
        </button>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-slate-600 dark:text-slate-300">{t("phones.configHelp")}</p>
        {config.isError && (
          <p role="alert" className="text-red-700 dark:text-red-400">
            {t(errorKey(config.error, PHONE_ERRORS))}
          </p>
        )}
        {config.isPending && <Spinner />}
        {config.data && (
          <>
            <p className="text-sm">
              {t("phones.configFile")}{" "}
              <span dir="ltr" className="font-mono">
                {config.data.file_name}
              </span>
            </p>
            <pre
              dir="ltr"
              data-testid="phone-config"
              className="max-h-96 overflow-auto rounded-md bg-slate-100 p-3 text-start text-xs dark:bg-slate-900"
            >
              {config.data.content}
            </pre>
          </>
        )}
      </div>
    </Dialog>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { CERTIFICATE_KEY, certificateApi } from "../api/certificate";
import { useAuth } from "../auth";

/** Dashboard: tells the admin when the panel's certificate needs a decision. */
export function CertificateNotice() {
  const { t } = useTranslation();
  const admin = useAuth().can("admin");
  const { data } = useQuery({ queryKey: CERTIFICATE_KEY, queryFn: certificateApi.get, enabled: admin });
  if (!admin || !data?.https || !data.problems.length) return null;
  return (
    <p
      role="alert"
      data-testid="certificate-notice"
      className="rounded-md bg-amber-100 p-3 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100"
    >
      {t("dashboard.certificateNotice")}{" "}
      <Link to="/system" className="font-semibold underline">
        {t("dashboard.certificateOpen")}
      </Link>
    </p>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { CERTIFICATE_KEY, certificateApi } from "../api/certificate";
import { useAuth } from "../auth";
import { note } from "../components/Form";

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
      className={note.warn}
    >
      {t("dashboard.certificateNotice")}{" "}
      <Link to="/system" className="font-semibold underline">
        {t("dashboard.certificateOpen")}
      </Link>
    </p>
  );
}

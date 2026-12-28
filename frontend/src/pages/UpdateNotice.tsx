import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { UPDATE_KEY, updateApi } from "../api/update";
import { useAuth } from "../auth";

/** Dashboard: tells the admin that there is a new release. */
export function UpdateNotice() {
  const { t } = useTranslation();
  const admin = useAuth().can("admin");
  const { data } = useQuery({ queryKey: UPDATE_KEY, queryFn: updateApi.get, enabled: admin });
  if (!admin || !data?.latest || data.unavailable || data.running) return null;
  return (
    <p
      role="status"
      data-testid="update-notice"
      className="rounded-md bg-teal-100 p-3 text-teal-900 dark:bg-teal-900/40 dark:text-teal-100"
    >
      {t("dashboard.updateNotice", { version: data.latest.version })}{" "}
      <Link to="/system" className="font-semibold underline">
        {t("dashboard.updateOpen")}
      </Link>
    </p>
  );
}

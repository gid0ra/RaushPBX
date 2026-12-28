import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { BACKUPS_KEY, backupsApi } from "../api/backups";
import { useAuth } from "../auth";

/** Dashboard: tells the admin when a backup or a copy failed or is overdue. */
export function BackupNotice() {
  const { t } = useTranslation();
  const admin = useAuth().can("admin");
  const { data } = useQuery({ queryKey: BACKUPS_KEY, queryFn: backupsApi.get, enabled: admin });
  if (!admin || !data?.problems.length) return null;
  return (
    <p
      role="alert"
      data-testid="backup-notice"
      className="rounded-md bg-amber-100 p-3 text-amber-900 dark:bg-amber-900/40 dark:text-amber-100"
    >
      {t("dashboard.backupNotice")}{" "}
      <Link to="/system" className="font-semibold underline">
        {t("dashboard.backupOpen")}
      </Link>
    </p>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { BACKUPS_KEY, backupsApi } from "../api/backups";
import { useAuth } from "../auth";
import { note } from "../components/Form";

/** Dashboard: tells the admin when a backup or a copy failed or is overdue. */
export function BackupNotice() {
  const { t } = useTranslation();
  const canManage = useAuth().can("system.manage");
  const { data } = useQuery({ queryKey: BACKUPS_KEY, queryFn: backupsApi.get, enabled: canManage });
  if (!canManage || !data?.problems.length) return null;
  return (
    <p
      role="alert"
      data-testid="backup-notice"
      className={note.warn}
    >
      {t("dashboard.backupNotice")}{" "}
      <Link to="/system" className="font-semibold underline">
        {t("dashboard.backupOpen")}
      </Link>
    </p>
  );
}

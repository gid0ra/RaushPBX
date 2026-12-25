import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, errorKey } from "../api/client";
import { btn, Dialog } from "./Dialog";

export type ImportReport = {
  dry_run: boolean;
  total_rows: number;
  valid_rows: number;
  created: number;
  errors: { row: number; field: string; code: string; message: string }[];
};

/** CSV import wizard: choose file → check (dry run) → confirm → result. */
export function ImportDialog({
  onClose,
  importFile,
  templateUrl,
  help,
  known,
  queryKey,
}: {
  onClose: () => void;
  importFile: (file: File, dryRun: boolean) => Promise<ImportReport>;
  templateUrl: string;
  /** Translated help text above the file field. */
  help: string;
  /** Error codes that have a translation (errors.<code>). */
  known: readonly string[];
  /** Query to refresh after an import. */
  queryKey: readonly string[];
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);

  const check = useMutation({
    mutationFn: (f: File) => importFile(f, true),
    onSuccess: setReport,
  });
  const run = useMutation({
    mutationFn: (f: File) => importFile(f, false),
    onSuccess: (r) => {
      setReport(r);
      void queryClient.invalidateQueries({ queryKey });
    },
    onError: (e) => {
      // 422 with a report: rows became invalid between check and import.
      if (e instanceof ApiError && e.body && typeof e.body === "object" && "errors" in e.body) {
        setReport(e.body as ImportReport);
      }
    },
  });

  const done = report && !report.dry_run && report.created > 0;
  const error = check.error ?? run.error;
  const reportError = error instanceof ApiError && report && !report.dry_run;

  function choose(f: File | null) {
    setFile(f);
    setReport(null);
    check.reset();
    run.reset();
    if (f) check.mutate(f);
  }

  return (
    <Dialog
      title={t("import.title")}
      onClose={onClose}
      footer={
        done ? (
          <button type="button" onClick={onClose} className={btn.primary}>
            {t("common.done")}
          </button>
        ) : (
          <>
            <button type="button" onClick={onClose} className={btn.secondary}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className={btn.primary}
              disabled={!file || !report || report.errors.length > 0 || report.valid_rows === 0 || run.isPending}
              onClick={() => file && run.mutate(file)}
            >
              {run.isPending
                ? t("import.importing")
                : t("import.confirm", { count: report?.valid_rows ?? 0 })}
            </button>
          </>
        )
      }
    >
      {done ? (
        <p role="status" className="text-emerald-700 dark:text-emerald-400">
          {t("import.created", { count: report.created })}
        </p>
      ) : (
        <div className="space-y-4">
          <p className="text-sm text-slate-600 dark:text-slate-300">{help}</p>
          <a href={templateUrl} download className="inline-block text-sm text-teal-700 underline dark:text-teal-400">
            {t("import.template")}
          </a>
          <div>
            <label htmlFor="import-file" className="block text-sm font-medium">
              {t("import.file")}
            </label>
            <input
              id="import-file"
              type="file"
              accept=".csv,text/csv"
              className="mt-1 block w-full text-sm"
              onChange={(e) => {
                choose(e.target.files?.[0] ?? null);
                // Allow choosing the same (corrected) file again.
                e.target.value = "";
              }}
            />
          </div>
          {check.isPending && <p role="status">{t("import.checking")}</p>}
          {error && !reportError && (
            <p role="alert" className="text-red-700 dark:text-red-400">
              {t(errorKey(error, known))}
            </p>
          )}
          {report && <ReportView report={report} known={known} />}
        </div>
      )}
    </Dialog>
  );
}

function ReportView({ report, known }: { report: ImportReport; known: readonly string[] }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-3" data-testid="import-report">
      <p>
        {t("import.summary", { total: report.total_rows, valid: report.valid_rows })}
      </p>
      {report.errors.length > 0 && (
        <>
          <p role="alert" className="font-semibold text-red-700 dark:text-red-400">
            {t("import.hasErrors", { count: report.errors.length })}
          </p>
          <div className="max-h-60 overflow-y-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-start text-slate-500">
                  <th className="p-1 text-start">{t("import.row")}</th>
                  <th className="p-1 text-start">{t("import.field")}</th>
                  <th className="p-1 text-start">{t("import.problem")}</th>
                </tr>
              </thead>
              <tbody>
                {report.errors.map((e) => (
                  <tr key={`${e.row}-${e.field}-${e.code}`} className="border-t border-slate-200 dark:border-slate-700">
                    <td className="p-1">{e.row}</td>
                    <td className="p-1" dir="ltr">
                      {e.field}
                    </td>
                    <td className="p-1">
                      {known.includes(e.code)
                        ? t(`errors.${e.code}`)
                        : e.message}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

import { useTranslation } from "react-i18next";

export function Spinner() {
  const { t } = useTranslation();
  return (
    <div role="status" className="flex justify-center p-8 text-slate-500">
      <span className="size-6 animate-spin rounded-full border-2 border-current border-t-transparent" />
      <span className="sr-only">{t("common.loading")}</span>
    </div>
  );
}

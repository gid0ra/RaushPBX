import { useTranslation } from "react-i18next";
import { Link } from "react-router";

export function NoAccessPage() {
  const { t } = useTranslation();
  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-bold">{t("noAccess.title")}</h1>
      <p className="text-slate-600 dark:text-slate-300">{t("noAccess.text")}</p>
      <Link to="/" className="text-teal-700 underline dark:text-teal-400">
        {t("notFound.back")}
      </Link>
    </section>
  );
}

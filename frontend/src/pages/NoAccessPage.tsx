import { useTranslation } from "react-i18next";
import { Link } from "react-router";

export function NoAccessPage() {
  const { t } = useTranslation();
  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-bold">{t("noAccess.title")}</h1>
      <p className="text-ink2">{t("noAccess.text")}</p>
      <Link to="/" className="text-link underline">
        {t("notFound.back")}
      </Link>
    </section>
  );
}

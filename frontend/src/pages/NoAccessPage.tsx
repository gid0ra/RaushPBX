import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { PageHead } from "../components/PageHead";

export function NoAccessPage() {
  const { t } = useTranslation();
  return (
    <section className="space-y-4">
      <PageHead title={t("noAccess.title")} />
      <p className="text-ink2">{t("noAccess.text")}</p>
      <Link to="/" className="text-link underline">
        {t("notFound.back")}
      </Link>
    </section>
  );
}

import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { PageHead } from "../components/PageHead";

export function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <section className="space-y-4">
      <PageHead title={t("notFound.title")} />
      <Link to="/" className="text-link underline">
        {t("notFound.back")}
      </Link>
    </section>
  );
}

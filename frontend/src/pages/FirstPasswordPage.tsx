import { useTranslation } from "react-i18next";

import type { Me } from "../api/client";
import { card } from "../components/Form";
import { PasswordForm } from "../components/OwnPassword";

/** After the first sign-in with a password that the panel made: nothing else is open until then. */
export function FirstPasswordPage({ user }: { user: Me }) {
  const { t } = useTranslation();
  return (
    <section className={`${card} mx-auto mt-6 max-w-lg space-y-4 p-6`}>
      <h1 className="text-xl font-bold">{t("password.firstTitle")}</h1>
      <p className="text-ink2">{t("password.firstText")}</p>
      <PasswordForm user={user} />
    </section>
  );
}

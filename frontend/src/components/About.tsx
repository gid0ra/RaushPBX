import { useTranslation } from "react-i18next";

import { Dialog } from "./Dialog";

const link = "rounded-xs text-link underline";
const outside = { target: "_blank", rel: "noreferrer" };

/** The AGPL (section 13) asks for the first one: everybody who uses the panel can get its source.
 * The second is made by licenses.mjs. */
export function LegalLinks() {
  const { t } = useTranslation();
  return (
    <span className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs">
      <a href={__SOURCE_URL__} {...outside} className={link}>
        {t("nav.source")}
      </a>
      <a href="/licenses.txt" {...outside} className={link}>
        {t("nav.licenses")}
      </a>
    </span>
  );
}

export function About({ onClose }: { onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const links = [
    { href: __SOURCE_URL__, label: "about.source" },
    { href: "/licenses.txt", label: "about.licenses" },
    // The guide of the same version.
    { href: `${__SOURCE_URL__}/docs/admin-guide${i18n.language === "fa" ? ".fa" : ""}.md`, label: "about.guide" },
  ];
  return (
    <Dialog title={t("about.title")} onClose={onClose}>
      <p className="font-semibold">
        {t("about.version")} <bdi dir="ltr">{__VERSION__}</bdi>
      </p>
      <p className="mt-1 text-ink2">{t("about.license")}</p>
      <ul className="mt-4 space-y-3">
        {links.map((l) => (
          <li key={l.label}>
            <a href={l.href} {...outside} className={link}>
              {t(l.label)}
            </a>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

import { useTranslation } from "react-i18next";

/** The two fixed roles are named by the panel, the others by whoever made them. */
export function useRoleName() {
  const { t } = useTranslation();
  return (key: string, name: string | null) => name ?? t(`role.${key}`);
}

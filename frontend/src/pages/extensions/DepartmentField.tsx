import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { DEPARTMENTS_KEY, extensionsApi } from "../../api/extensions";
import { inputClass } from "../../components/Dialog";
import { describedBy, Field } from "../../components/Form";

const ID = "ext-department";
const LIST = "ext-departments";

/** Optional; offers the departments in use while typing, so that one does not get two spellings. */
export function DepartmentField({
  value,
  error,
  onChange,
}: {
  value: string;
  error?: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const known = useQuery({ queryKey: DEPARTMENTS_KEY, queryFn: extensionsApi.departments });
  return (
    <Field id={ID} label={t("extensions.department")} error={error} help={t("extensions.form.departmentHelp")}>
      <input
        id={ID}
        className={inputClass}
        list={LIST}
        autoComplete="off"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        {...describedBy(ID, error, true)}
      />
      <datalist id={LIST}>
        {known.data?.map((name) => <option key={name} value={name} />)}
      </datalist>
    </Field>
  );
}

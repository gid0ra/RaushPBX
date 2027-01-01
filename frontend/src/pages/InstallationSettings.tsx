import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type Installation,
  INSTALLATION_ERRORS,
  INSTALLATION_KEY,
  installationApi,
  PUBLIC_INSTALLATION_KEY,
} from "../api/installation";
import { btn, inputClass } from "../components/Dialog";
import { card, describedBy, ErrorAlert, Field } from "../components/Form";

/** Admin: the name that tells this installation from others. */
export function InstallationSettings() {
  const query = useQuery({ queryKey: INSTALLATION_KEY, queryFn: installationApi.get });
  if (!query.data) return null;
  return <NameForm current={query.data} />;
}

function NameForm({ current }: { current: Installation }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState(current.name);
  const aria = describedBy("installation-name", undefined, true);
  const save = useMutation({
    mutationFn: () => installationApi.save(name),
    onSuccess: (data) => {
      setName(data.name);
      queryClient.setQueryData(INSTALLATION_KEY, data);
      queryClient.setQueryData(PUBLIC_INSTALLATION_KEY, { name: data.name, test: data.test });
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <form onSubmit={onSubmit} noValidate className={`${card} space-y-4 p-5`}>
      <h2 className="text-lg font-semibold">{t("installation.title")}</h2>
      {save.isError && <ErrorAlert error={save.error} known={INSTALLATION_ERRORS} />}
      {save.isSuccess && (
        <p role="status" className="text-sm text-good">
          {t("installation.saved")}
        </p>
      )}
      <Field id="installation-name" label={t("installation.name")} help={t("installation.help")}>
        <input
          id="installation-name"
          className={`${inputClass} max-w-80`}
          dir="auto"
          maxLength={40}
          placeholder={current.host_name}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            save.reset();
          }}
          {...aria}
        />
      </Field>
      <div className="flex justify-end">
        <button type="submit" disabled={save.isPending} className={btn.primary}>
          {save.isPending ? t("common.saving") : t("common.save")}
        </button>
      </div>
    </form>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { ApiError, apiGet, type Health } from "../api/client";

type HealthView = "checking" | "ok" | "degraded" | "unreachable";

function useHealth(): HealthView {
  const { data, error, isPending } = useQuery({
    queryKey: ["health"],
    queryFn: () => apiGet<Health>("/health"),
    refetchInterval: 15_000,
    retry: false,
  });
  if (isPending) return "checking";
  if (data) return data.status === "ok" ? "ok" : "degraded";
  return error instanceof ApiError && error.status === 503 ? "degraded" : "unreachable";
}

const DOT: Record<HealthView, string> = {
  checking: "bg-slate-400",
  ok: "bg-emerald-500",
  degraded: "bg-amber-500",
  unreachable: "bg-red-500",
};

export function HomePage() {
  const { t } = useTranslation();
  const health = useHealth();
  return (
    <section className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">{t("home.title")}</h1>
        <p className="mt-2 text-slate-600 dark:text-slate-300">{t("home.intro")}</p>
      </div>
      <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-800">
        <h2 className="text-sm font-semibold text-slate-500 dark:text-slate-400">
          {t("health.title")}
        </h2>
        <p className="mt-2 flex items-center gap-2" data-testid="health">
          <span aria-hidden="true" className={`inline-block size-3 rounded-full ${DOT[health]}`} />
          {t(`health.${health}`)}
        </p>
      </div>
    </section>
  );
}

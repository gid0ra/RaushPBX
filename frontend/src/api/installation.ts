import { apiGet, apiPut } from "./client";

export type PublicInstallation = { name: string; test: boolean };
export type Installation = PublicInstallation & { host_name: string };

export const PUBLIC_INSTALLATION_KEY = ["installation"];
export const INSTALLATION_KEY = ["settings", "installation"];
export const INSTALLATION_ERRORS = ["installation.invalid_name"] as const;

export const installationApi = {
  /** Also without signing in. */
  public: () => apiGet<PublicInstallation>("/installation"),
  get: () => apiGet<Installation>("/settings/installation"),
  save: (name: string) => apiPut<Installation>("/settings/installation", { name }),
};

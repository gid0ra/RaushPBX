import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export type CertificateProblem =
  | "address_changed"
  | "name_changed"
  | "own_expired"
  | "own_expires"
  | "own_address"
  | "missing";

export type Certificate = {
  https: boolean;
  own: boolean;
  names: string[];
  addresses: string[];
  not_after: string | null;
  fingerprint: string | null;
  ca_fingerprint: string | null;
  device_name: string | null;
  device_addresses: string[];
  problems: CertificateProblem[];
};

const PATH = "/settings/certificate";

export const CERTIFICATE_KEY = ["settings", "certificate"];
export const CA_URL = `/api${PATH}/ca`;

export const certificateApi = {
  get: () => apiGet<Certificate>(PATH),
  newCa: () => apiPost<Certificate>(`${PATH}/new-ca`),
  useOwn: (certificate: string, key: string) => apiPut<Certificate>(`${PATH}/own`, { certificate, key }),
  removeOwn: () => apiDelete(`${PATH}/own`),
};

/** Small fetch wrapper. API errors carry a stable `code` that the UI translates (errors.<code>). */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    /** The parsed response body, for errors that carry a report. */
    public body: unknown = null,
  ) {
    super(message);
  }
}

/** Called for every 401 from the API, so the app can end the session in one place. */
let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

/** Called when the API refuses something: the role may have changed since the panel asked for it. */
let onForbidden: (() => void) | null = null;
export function setForbiddenHandler(handler: (() => void) | null): void {
  onForbidden = handler;
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  headers: Record<string, string> = {},
  signal?: AbortSignal,
): Promise<T> {
  let resp: Response;
  // A form or a file goes as it is.
  const raw = body instanceof FormData || body instanceof Blob;
  try {
    resp = await fetch(`/api${path}`, {
      method,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        ...(body === undefined || raw ? {} : { "Content-Type": "application/json" }),
        ...headers,
      },
      body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
      signal,
    });
  } catch {
    throw new ApiError(0, "network", "network error");
  }
  if (resp.status === 204) return undefined as T;
  const data: unknown = await resp.json().catch(() => null);
  if (!resp.ok) {
    const error = (data as { error?: { code?: string; message?: string } } | null)?.error;
    const err = new ApiError(resp.status, error?.code ?? "unknown", error?.message ?? "", data);
    if (resp.status === 401 && err.code === "auth.not_authenticated") onUnauthorized?.();
    if (resp.status === 403 && err.code === "auth.forbidden") onForbidden?.();
    throw err;
  }
  return data as T;
}

/** With a signal the request ends when nobody waits for it any more. */
export const apiGet = <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, undefined, {}, signal);
export const apiPost = <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
  request<T>("POST", path, body, headers);
export const apiPatch = <T>(path: string, body: unknown) => request<T>("PATCH", path, body);
export const apiPut = <T>(path: string, body: unknown) => request<T>("PUT", path, body);
export const apiDelete = (path: string) => request<void>("DELETE", path);

/** Translation key for an error; unknown codes fall back to a generic message. */
export function errorKey(error: unknown, known: readonly string[]): string {
  if (error instanceof ApiError) {
    if (error.code === "network") return "errors.network";
    if (known.includes(error.code)) return `errors.${error.code}`;
  }
  return "errors.unknown";
}

export type Health = { status: "ok" | "degraded"; version: string; checks: Record<string, string> };
export type Me = {
  id: number;
  username: string;
  /** admin, operator, or the key of a role made here. */
  role: string;
  /** Name of a role made here; the two fixed ones are translated. */
  role_name: string | null;
  permissions: string[];
  /** The panel made the password: nothing else is open until the user has chosen one. */
  must_change_password: boolean;
  last_login_at: string | null;
  timezone: string;
};

/** Small fetch wrapper. API errors carry a stable `code` that the UI translates (errors.<code>). */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

export async function apiGet<T>(path: string): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(`/api${path}`, {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
  } catch {
    throw new ApiError(0, "network", "network error");
  }
  const body: unknown = await resp.json().catch(() => null);
  if (!resp.ok) {
    const error = (body as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ApiError(resp.status, error?.code ?? "unknown", error?.message ?? resp.statusText);
  }
  return body as T;
}

export type Health = { status: "ok" | "degraded"; version: string; checks: Record<string, string> };

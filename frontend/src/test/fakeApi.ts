import { vi } from "vitest";

type Reply = { status: number; body?: unknown };
type Handler = (init: RequestInit | undefined, url: URL) => Reply;

/** What the lists of the other routes would give for `GET /names`. */
function names(routes: Record<string, Handler | Reply>) {
  const list = (path: string) => {
    const route = routes[`GET ${path}`];
    const reply = typeof route === "function" ? route(undefined, new URL(path, "http://localhost")) : route;
    const body = reply?.status === 200 ? (reply.body as unknown[] | { items: unknown[] }) : [];
    return Array.isArray(body) ? body : (body?.items ?? []);
  };
  return {
    extensions: list("/extensions"),
    menus: list("/menus"),
    groups: list("/ring-groups"),
    queues: list("/queues"),
    trunks: list("/trunks"),
    schedules: list("/schedules"),
    sounds: list("/sounds"),
  };
}

/** A tiny fake of the RaushPBX API: route "METHOD /path" to a handler. */
export function fakeApi(routes: Record<string, Handler | Reply>) {
  const calls: string[] = [];
  const impl = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const key = `${init?.method ?? "GET"} ${url.pathname.replace(/^\/api/, "")}`;
    calls.push(key + url.search);
    const route = routes[key] ?? (key === "GET /names" ? { status: 200, body: names(routes) } : undefined);
    if (!route) return new Response(JSON.stringify({ error: { code: "not_found" } }), { status: 404 });
    const reply = typeof route === "function" ? route(init, url) : route;
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body === undefined ? {} : reply.body), {
      status: reply.status,
      headers: { "Content-Type": "application/json" },
    });
  };
  vi.stubGlobal("fetch", vi.fn(impl));
  return calls;
}

const AREAS = ["extensions", "phones", "trunks", "routes", "menus", "groups", "queues", "voicemail", "sounds", "hours"];
const VIEW = ["dashboard.view", "reports.view", "settings.view", ...AREAS.map((a) => `${a}.view`)];
const MANAGE = [
  "reports.manage", "voicemail.listen", "extensions.secrets", "phones.secrets", "trunks.secrets", "backups.restore",
  "system.settings", "system.network", "system.backups", "system.update", "users.manage",
  "recordings.settings", "recordings.listen", "recordings.download", "recordings.delete", ...AREAS.map((a) => `${a}.manage`),
];

export const ADMIN = { id: 1, username: "admin", role: "admin", role_name: null, permissions: [...VIEW, ...MANAGE], last_login_at: null, timezone: "Asia/Tehran" };
export const OPERATOR = { id: 2, username: "oper", role: "operator", role_name: null, permissions: VIEW, last_login_at: null, timezone: "Asia/Tehran" };
export const HEALTH = { status: 200, body: { status: "ok", version: "0.1.0", checks: {} } };
export const ANON = { status: 401, body: { error: { code: "auth.not_authenticated" } } };

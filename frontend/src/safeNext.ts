/**
 * Return address after login. Only a path on this site is accepted; anything the
 * browser would resolve to another origin (//host, /\host, schemes, control
 * characters) falls back to "/".
 */
function hasControlChar(value: string): boolean {
  return [...value].some((c) => c.charCodeAt(0) < 0x20 || c.charCodeAt(0) === 0x7f);
}

export function safeNext(next: string | null, origin = window.location.origin): string {
  if (!next || !next.startsWith("/") || next.includes("\\") || hasControlChar(next)) return "/";
  let url: URL;
  try {
    url = new URL(next, origin);
  } catch {
    return "/";
  }
  if (url.origin !== origin) return "/";
  const path = url.pathname + url.search + url.hash;
  return path.startsWith("//") ? "/" : path;
}

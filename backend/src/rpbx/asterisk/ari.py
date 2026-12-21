"""Minimal Asterisk REST Interface client (loopback only)."""

import httpx2


class AriError(Exception):
    pass


class AriClient:
    def __init__(self, base_url: str, user: str, password: str, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._auth = (user, password)
        self._timeout = timeout

    async def _request(self, method: str, path: str) -> httpx2.Response:
        try:
            async with httpx2.AsyncClient(
                base_url=self._base_url, auth=self._auth, timeout=self._timeout
            ) as client:
                resp = await client.request(method, path)
        except httpx2.HTTPError as exc:
            raise AriError(f"ARI {method} {path}: {exc.__class__.__name__}") from exc
        if resp.status_code >= 400:
            raise AriError(f"ARI {method} {path}: HTTP {resp.status_code}")
        return resp

    async def reload_module(self, module: str) -> None:
        await self._request("PUT", f"/asterisk/modules/{module}")

    async def pjsip_endpoints(self) -> set[str]:
        resp = await self._request("GET", "/endpoints/PJSIP")
        return {e["resource"] for e in resp.json()}

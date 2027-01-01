"""Minimal Asterisk REST Interface client (loopback only)."""

import httpx2


class AriError(Exception):
    pass


class AriClient:
    def __init__(self, base_url: str, user: str, password: str, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._auth = (user, password)
        self._timeout = timeout

    async def _request(
        self, method: str, path: str, ok_statuses: tuple[int, ...] = ()
    ) -> httpx2.Response:
        try:
            async with httpx2.AsyncClient(
                base_url=self._base_url, auth=self._auth, timeout=self._timeout
            ) as client:
                resp = await client.request(method, path)
        except httpx2.HTTPError as exc:
            raise AriError(f"ARI {method} {path}: {exc.__class__.__name__}") from exc
        if resp.status_code >= 400 and resp.status_code not in ok_statuses:
            raise AriError(f"ARI {method} {path}: HTTP {resp.status_code}")
        return resp

    async def reload_module(self, module: str) -> None:
        await self._request("PUT", f"/asterisk/modules/{module}")

    async def restart_module(self, module: str) -> None:
        """Unload and load a module again. A reload skips a module whose config file did not
        change; this makes it start from scratch (connect, read its table, ...)."""
        await self._request("DELETE", f"/asterisk/modules/{module}", ok_statuses=(404, 409))
        await self._request("POST", f"/asterisk/modules/{module}")

    async def pjsip_endpoints(self) -> set[str]:
        """Endpoints Asterisk has seen since it started. Removed ones stay in this list until a
        restart, so use ``endpoint_configured`` to know whether one is really configured.
        Before it has seen the first one (new installation) the answer is 404."""
        resp = await self._request("GET", "/endpoints/PJSIP", ok_statuses=(404,))
        if resp.status_code == 404:
            return set()
        return {e["resource"] for e in resp.json()}

    async def endpoint_configured(self, endpoint: str) -> bool:
        """True if the PJSIP endpoint exists in the loaded configuration (sorcery lookup)."""
        resp = await self._request(
            "GET", f"/asterisk/config/dynamic/res_pjsip/endpoint/{endpoint}", ok_statuses=(404,)
        )
        return resp.status_code == 200

    async def info(self) -> dict:
        resp = await self._request("GET", "/asterisk/info?only=system,status")
        return resp.json()

"""Provisioning server for desk phones: ``rpbx-prov`` on the phone LAN (port 8485).

A phone fetches ``http://<pbx>:8485/p/<token>/<file>``. The token is random and belongs to
one phone; only that phone's own file is served, only to addresses in RPBX_LAN_CIDR, and
every answer with settings is written to the audit log. Plain HTTP on the LAN was the
owner's decision for v0.7 (most desk phones cannot check a certificate of a local server).
"""

import hashlib
import ipaddress
import logging
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import redis.asyncio as aioredis
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from rpbx import phone_config, phones, softphone
from rpbx.audit import audit
from rpbx.config import Settings, get_settings
from rpbx.crypto import SecretBox
from rpbx.db import make_engine, make_sessionmaker
from rpbx.errors import AppError
from rpbx.log import configure_logging
from rpbx.models import Extension, Phone

log = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
# A MAC address in a phone's User-Agent (Yealink, Grandstream and Cisco send theirs).
_UA_MAC = re.compile(r"(?<![0-9A-Fa-f])((?:[0-9A-Fa-f]{2}[:-]?){5}[0-9A-Fa-f]{2})(?![0-9A-Fa-f])")
BAD_TOKEN_LIMIT = 20  # unknown links from one address within BAD_TOKEN_WINDOW seconds
BAD_TOKEN_WINDOW = 600
CONTENT_TYPES = {".cfg": "text/plain", ".xml": "application/xml", ".txt": "text/plain"}


def new_token() -> str:
    return secrets.token_urlsafe(24)  # 32 characters


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def base_url(address: str, port: int, token: str) -> str:
    return f"http://{address}:{port}/p/{token}/"


def accepted_files(vendor: str, mac: str) -> set[str]:
    name = phone_config.file_name(vendor, mac)
    names = {name, name.upper().replace(".CFG", ".cfg").replace(".XML", ".xml")}
    if vendor == "grandstream":
        names.add(f"cfg{mac}")  # older Grandstream firmware asks without .xml
    return names


def user_agent_macs(user_agent: str) -> set[str]:
    return {re.sub(r"[:-]", "", m).lower() for m in _UA_MAC.findall(user_agent or "")}


def _in_lan(ip: str | None, lan_cidr: str) -> bool:
    try:
        return ip is not None and ipaddress.ip_address(ip) in ipaddress.ip_network(
            lan_cidr, strict=False
        )
    except ValueError:
        return False


def _not_found() -> Response:
    return PlainTextResponse("Not found\n", status_code=404)


def create_prov_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = make_engine(settings.database_url)
        app.state.sessionmaker = make_sessionmaker(app.state.engine)
        app.state.redis = aioredis.from_url(settings.redis_url, decode_responses=True)
        try:
            yield
        finally:
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.secret_box = SecretBox(settings.secret_key)

    async def gate(request: Request) -> tuple[str, Response | None]:
        """LAN check and per-address limits; returns the client address and a refusal."""
        ip = request.client.host if request.client else None
        if ip is None or not _in_lan(ip, settings.lan_cidr):
            return "", PlainTextResponse("Forbidden\n", status_code=403)
        redis = request.app.state.redis
        minute = int(datetime.now(UTC).timestamp() // 60)
        rate_key = f"rpbx:prov:rate:{ip}:{minute}"
        count = await redis.incr(rate_key)
        if count == 1:
            await redis.expire(rate_key, 120)
        bad_count = int(await redis.get(f"rpbx:prov:bad:{ip}") or 0)
        if count > settings.prov_requests_per_minute or bad_count >= BAD_TOKEN_LIMIT:
            return ip, PlainTextResponse("Too many requests\n", status_code=429)
        return ip, None

    async def bad(request: Request, ip: str) -> Response:
        """An unknown link: counted, so that guessing gets the address blocked."""
        redis = request.app.state.redis
        if await redis.incr(f"rpbx:prov:bad:{ip}") == 1:
            await redis.expire(f"rpbx:prov:bad:{ip}", BAD_TOKEN_WINDOW)
        return _not_found()

    @app.get("/p/{token}/{file_name}", include_in_schema=False)
    async def provision(token: str, file_name: str, request: Request) -> Response:
        ip, refused = await gate(request)
        if refused is not None:
            return refused
        if not TOKEN_RE.match(token):
            return await bad(request, ip)
        async with request.app.state.sessionmaker() as db:
            phone = await db.scalar(select(Phone).where(Phone.prov_token_hash == token_hash(token)))
            if phone is None:
                return await bad(request, ip)
            if file_name not in accepted_files(phone.vendor, phone.mac):
                return _not_found()  # common files such as y000000000000.cfg: not used
            agent = request.headers.get("user-agent", "")[:200]
            macs = user_agent_macs(agent)
            if macs and phone.mac not in macs:
                audit(
                    db,
                    "phone.provision_refused",
                    actor="provisioning",
                    target=phone.mac,
                    ip=ip,
                    details={"reason": "other_mac", "user_agent": agent},
                )
                await db.commit()
                return _not_found()
            try:
                values = await phones.phone_settings(
                    db, settings, request.app.state.secret_box, phone
                )
            except AppError:
                return _not_found()
            try:
                content = phone_config.render(phone.vendor, values)
            except AppError:
                log.warning("phone %s: settings could not be rendered", phone.mac)
                return PlainTextResponse("Error\n", status_code=500)
            phone.prov_fetched_at = datetime.now(UTC)
            phone.prov_fetched_ip = ip
            audit(
                db,
                "phone.provision",
                actor="provisioning",
                target=phone.mac,
                ip=ip,
                details={"file": file_name, "user_agent": agent},
            )
            await db.commit()
        suffix = file_name[file_name.rfind(".") :] if "." in file_name else ".xml"
        return Response(
            content,
            media_type=CONTENT_TYPES.get(suffix, "text/plain"),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/s/{token}/{file_name}", include_in_schema=False)
    async def softphone_setup(token: str, file_name: str, request: Request) -> Response:
        """A softphone's one-time setup link (rpbx.softphone): used once, then gone."""
        ip, refused = await gate(request)
        if refused is not None:
            return refused
        if not TOKEN_RE.match(token) or file_name != softphone.FILE_NAME:
            return await bad(request, ip)
        bound = await request.app.state.redis.getdel(softphone.redis_key(token))
        if bound is None:
            return await bad(request, ip)
        number = bound.split(":")[1]
        server = phone_config.lan_address(settings.lan_cidr, settings.pbx_address)
        async with request.app.state.sessionmaker() as db:
            ext = await db.scalar(select(Extension).where(Extension.number == number))
            if (
                ext is None
                or server is None
                or softphone.binding(ext.id, ext.number, ext.secret_enc) != bound
            ):
                return _not_found()
            content = softphone.linphone_xml(
                server,
                ext.number,
                ext.display_name,
                request.app.state.secret_box.decrypt(ext.secret_enc),
            )
            audit(
                db,
                "extension.softphone_fetch",
                actor="provisioning",
                target=ext.number,
                ip=ip,
                details={"user_agent": request.headers.get("user-agent", "")[:200]},
            )
            await db.commit()
        return Response(
            content, media_type="application/xml", headers={"Cache-Control": "no-store"}
        )

    @app.get("/health", include_in_schema=False)
    async def health() -> Response:
        return PlainTextResponse("ok\n")

    @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT"], include_in_schema=False)
    async def anything_else(path: str) -> Response:
        return _not_found()

    return app


def main() -> None:
    """Entry point ``rpbx-prov``: listens only on the PBX address in RPBX_LAN_CIDR."""
    settings = get_settings()
    configure_logging(settings.log_level)
    host = phone_config.lan_address(settings.lan_cidr, settings.pbx_address)
    if host is None:
        raise SystemExit(
            "rpbx-prov: no local address in RPBX_LAN_CIDR; set RPBX_PBX_ADDRESS in .env"
        )
    uvicorn.run(
        "rpbx.provisioning:create_prov_app",
        factory=True,
        host=host,
        port=settings.prov_port,
        log_level=settings.log_level,
        proxy_headers=False,
        server_header=False,
        # Request lines hold the phone's token; fetches are in the audit log instead.
        access_log=False,
    )


if __name__ == "__main__":
    main()

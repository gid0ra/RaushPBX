"""Provisioning server for desk phones: ``rpbx-prov`` on the phone LAN (port 8485).

A phone fetches ``http://<pbx>:8485/p/<token>/<file>`` (one more ``/`` before the file is
accepted: Grandstream phones add it to a link that ends with one). The token is random and belongs
to one phone; only that phone's own file is served, only to the phone networks (rpbx.networks), and
every answer with settings is written to the audit log, refused requests too (without the token
and limited in number, rpbx.refusals). Plain HTTP on the LAN was the
owner's decision for v0.7 (most desk phones cannot check a certificate of a local server).

Cisco 79xx phones fetch their files over TFTP instead (UDP 69, rpbx.tftp): a phone's own file
only while an admin has opened it (rpbx.tftp_window), files without secrets always.

The process starts as root only to bind UDP 69, then runs as the unprivileged rpbx user.
"""

import asyncio
import contextlib
import hashlib
import logging
import os
import re
import secrets
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import redis.asyncio as aioredis
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from rpbx import (
    call_settings,
    networks,
    phone_config,
    phone_refresh,
    phones,
    softphone,
    tftp,
    tftp_window,
)
from rpbx.asterisk.ami import AmiClient, AmiError
from rpbx.audit import audit
from rpbx.config import Settings, get_settings
from rpbx.crypto import SecretBox
from rpbx.db import make_engine, make_sessionmaker
from rpbx.errors import AppError
from rpbx.log import configure_logging
from rpbx.models import Extension, Phone
from rpbx.phone_refresh import user_agent_macs
from rpbx.refusals import RefusalLimit, hidden_path

log = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
BAD_TOKEN_LIMIT = 20  # unknown links from one address within BAD_TOKEN_WINDOW seconds
BAD_TOKEN_WINDOW = 600
CONTENT_TYPES = {".cfg": "text/plain", ".xml": "application/xml", ".txt": "text/plain"}


def new_token() -> str:
    return secrets.token_urlsafe(24)  # 32 characters


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def accepted_files(vendor: str, mac: str) -> set[str]:
    if vendor == "cisco-79xx":
        return set()  # these phones fetch over TFTP only
    name = phone_config.file_name(vendor, mac)
    names = {name, name.upper().replace(".CFG", ".cfg").replace(".XML", ".xml")}
    if vendor == "grandstream":
        names.add(f"cfg{mac}")  # older Grandstream firmware asks without .xml
    return names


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
        app.state.phone_networks = networks.PhoneNetworks(app.state.sessionmaker, settings)
        await app.state.phone_networks.refresh()
        watcher = asyncio.create_task(app.state.phone_networks.watch())
        try:
            yield
        finally:
            watcher.cancel()
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.secret_box = SecretBox(settings.secret_key)
    app.state.refusals = RefusalLimit("provisioning")

    async def refuse(
        request: Request,
        ip: str,
        reason: str,
        response: Response | None = None,
        target: str = "provisioning",
        **details: str,
    ) -> Response:
        """The answer to a refused request, after it was logged with the reason."""
        path = hidden_path(request.url.path)
        if app.state.refusals.allows(path, ip, reason):
            log.warning("provisioning: %r for %s refused: %s", path, ip, reason)
            try:
                async with app.state.sessionmaker() as db:
                    audit(
                        db,
                        "phone.provision_refused",
                        actor="provisioning",
                        target=target,
                        ip=ip or None,
                        details={"reason": reason, "file": path, "via": "http", **details},
                    )
                    await db.commit()
            except (SQLAlchemyError, OSError):
                log.exception("provisioning: a refused request was not written to the audit log")
        return response or _not_found()

    async def gate(request: Request) -> tuple[str, Response | None]:
        """Phone network check and per-address limits; returns the client address and a refusal."""
        ip = request.client.host if request.client else None
        if ip is None or not request.app.state.phone_networks.allows(ip):
            answer = PlainTextResponse("Forbidden\n", status_code=403)
            return "", await refuse(request, ip or "", "outside_networks", answer)
        redis = request.app.state.redis
        minute = int(datetime.now(UTC).timestamp() // 60)
        rate_key = f"rpbx:prov:rate:{ip}:{minute}"
        count = await redis.incr(rate_key)
        if count == 1:
            await redis.expire(rate_key, 120)
        bad_count = int(await redis.get(f"rpbx:prov:bad:{ip}") or 0)
        if count > settings.prov_requests_per_minute or bad_count >= BAD_TOKEN_LIMIT:
            answer = PlainTextResponse("Too many requests\n", status_code=429)
            return ip, await refuse(request, ip, "too_many_requests", answer)
        return ip, None

    async def bad(request: Request, ip: str) -> Response:
        """An unknown link: counted, so that guessing gets the address blocked."""
        redis = request.app.state.redis
        if await redis.incr(f"rpbx:prov:bad:{ip}") == 1:
            await redis.expire(f"rpbx:prov:bad:{ip}", BAD_TOKEN_WINDOW)
        return await refuse(request, ip, "unknown_link")

    # Phones that were set up with a link ending in "/" keep it (Grandstream P237) and ask with
    # "//". Only this one more "/" is accepted.
    @app.get("/p/{token}//{file_name}", include_in_schema=False)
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
                # Also common files such as y000000000000.cfg: not used.
                return await refuse(request, ip, "other_file", target=phone.mac)
            agent = request.headers.get("user-agent", "")[:200]
            macs = user_agent_macs(agent)
            if macs and phone.mac not in macs:
                return await refuse(request, ip, "other_mac", target=phone.mac, user_agent=agent)
            try:
                values = await phones.phone_settings(
                    db, settings, request.app.state.secret_box, phone
                )
            except AppError as exc:
                return await refuse(request, ip, exc.code, target=phone.mac)
            try:
                content = phone_config.render(phone.vendor, values)
            except AppError:
                log.warning("phone %s: settings could not be rendered", phone.mac)
                answer = PlainTextResponse("Error\n", status_code=500)
                return await refuse(request, ip, "not_rendered", answer, target=phone.mac)
            await phone_refresh.fetched(
                request.app.state.redis, request.app.state.secret_box, phone, ip, values
            )
            if values.web_password_set_at is not None:
                phone.web_password_fetched = values.web_password_set_at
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
        async with request.app.state.sessionmaker() as db:
            server = await networks.pbx_address(db, settings)
            ext = await db.scalar(select(Extension).where(Extension.number == number))
            if (
                ext is None
                or server is None
                or softphone.binding(ext.id, ext.number, ext.secret_enc) != bound
            ):
                return await refuse(request, ip, "link_ended", target=number)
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

    @app.get("/fw/{file_name:path}", include_in_schema=False)
    async def no_firmware(file_name: str, request: Request) -> Response:
        """Grandstream phones look for firmware here (P192) and not on the internet: none."""
        ip, refused = await gate(request)
        return refused or await refuse(request, ip, "no_firmware")

    @app.get("/health", include_in_schema=False)
    async def health() -> Response:
        return PlainTextResponse("ok\n")

    @app.api_route(
        "/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        include_in_schema=False,
    )
    async def anything_else(path: str, request: Request) -> Response:
        ip, refused = await gate(request)
        return refused or await refuse(request, ip, "other_path")

    return app


# Cisco 79xx: the phone's own file over TFTP, SEP<MAC>.cnf.xml or SIP<MAC>.cnf.
_CISCO_PHONE_FILE = re.compile(r"^(?:SEP|SIP)([0-9A-Fa-f]{12})\.cnf(?:\.xml)?$")
_FIRMWARE_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
MAX_FIRMWARE_BYTES = 64 * 1024 * 1024
FIRMWARE_CACHE_BYTES = 192 * 1024 * 1024
WATCH_SECONDS = 5.0
ADDRESS_FILE = Path("/run/rpbx-prov.address")


class TftpFiles:
    """What a Cisco 79xx phone gets over TFTP for a file name (rpbx.tftp resolver)."""

    def __init__(self, settings: Settings, sessionmaker, redis, box: SecretBox) -> None:
        self.settings = settings
        self.sessionmaker = sessionmaker
        self.redis = redis
        self.box = box
        # Firmware read once and shared by concurrent transfers: path -> ((mtime, size), bytes),
        # at most FIRMWARE_CACHE_BYTES in all (oldest dropped first).
        self._firmware_cache: dict[str, tuple[tuple[float, int], bytes]] = {}

    async def __call__(self, name: str, ip: str) -> bytes:
        """``name`` is a plain file name (tftp.plain_name). Raises tftp.Refused."""
        match = _CISCO_PHONE_FILE.match(name)
        if match:
            return await self._phone_file(name, match.group(1).lower(), ip)
        if name.lower() == "syncinfo.xml":
            sync = await phone_refresh.sync_file(self.redis, ip)
            if sync is None:
                raise tftp.Refused("not_found")
            return sync
        common = phone_config.cisco_common_file(name)
        if common is not None:
            return await self._common_file(common)
        firmware = self._firmware_file(name)
        if firmware is None:
            raise tftp.Refused("not_found")
        return firmware

    async def refused(self, name: str, ip: str, reason: str) -> None:
        """A refused request goes to the audit log (the server limits how often)."""
        match = _CISCO_PHONE_FILE.match(name.rsplit("/", 1)[-1])
        async with self.sessionmaker() as db:
            audit(
                db,
                "phone.provision_refused",
                actor="provisioning",
                target=match.group(1).lower() if match else "tftp",
                ip=ip,
                details={"reason": reason, "file": name, "via": "tftp"},
            )
            await db.commit()

    async def _common_file(self, name: str) -> bytes:
        async with self.sessionmaker() as db:
            server = await networks.pbx_address(db, self.settings)
            if server is None:
                raise tftp.Refused("no_server_address")
            zone = phone_config.phone_timezone(await call_settings.pbx_timezone(db))
        return phone_config.render_cisco_common(name, server, zone).encode()

    def _firmware_file(self, name: str) -> bytes | None:
        if not self.settings.tftp_dir or not _FIRMWARE_FILE.match(name):
            return None
        folder = Path(self.settings.tftp_dir)
        try:
            path = folder / name
            if not path.is_file():  # phones ask in varying case
                lowered = name.lower()
                path = next((p for p in folder.iterdir() if p.name.lower() == lowered), path)
            if (
                path.is_symlink()
                or not path.is_file()
                or path.resolve().parent != folder.resolve()
                or path.stat().st_size > MAX_FIRMWARE_BYTES
            ):
                return None
            stat = path.stat()
            version = (stat.st_mtime, stat.st_size)
            cached = self._firmware_cache.get(str(path))
            if cached is not None and cached[0] == version:
                return cached[1]
            content = path.read_bytes()
            self._firmware_cache[str(path)] = (version, content)
            while sum(len(c) for _, c in self._firmware_cache.values()) > FIRMWARE_CACHE_BYTES:
                del self._firmware_cache[next(iter(self._firmware_cache))]
            return content
        except OSError:
            return None

    async def _phone_file(self, name: str, mac: str, ip: str) -> bytes:
        async with self.sessionmaker() as db:
            phone = await db.scalar(select(Phone).where(Phone.mac == mac))
            if phone is None or phone.vendor != "cisco-79xx":
                raise tftp.Refused("unknown_phone")
            if name.lower() != phone_config.file_name(phone.vendor, mac, phone.model).lower():
                raise tftp.Refused("other_model")
            state = await tftp_window.get_window(self.redis, mac)
            if state is None:
                raise tftp.Refused("closed")
            window, ttl = state
            if window.numbers != phone.by_position:
                raise tftp.Refused("extension_changed")
            if not await tftp_window.claim(self.redis, mac, ip, ttl):
                # The first address that fetched the file owns the window: a second one asking
                # is someone else on the LAN (or a moved phone: open the file again).
                raise tftp.Refused("other_address")
            try:
                values = await phones.phone_settings(db, self.settings, self.box, phone)
                content = phone_config.render(phone.vendor, values)
            except AppError as exc:
                raise tftp.Refused(exc.code) from exc
            await tftp_window.record_fetch(self.redis, mac, window, ip, name)
            await phone_refresh.fetched(self.redis, self.box, phone, ip, values)
            audit(
                db,
                "phone.provision",
                actor="provisioning",
                target=mac,
                ip=ip,
                details={"file": name, "via": "tftp"},
            )
            await db.commit()
        return content.encode()


async def close_registered_windows(redis, ami, sessionmaker) -> list[str]:
    """Close the TFTP windows of phones whose extensions have all registered since; returns their
    MACs."""
    macs = await tftp_window.open_macs(redis)
    if not macs or ami is None:
        return []
    try:
        events = await ami.pjsip_contacts()
    except AmiError as exc:
        log.warning("tftp windows: contacts not read: %s", exc)
        return []
    async with sessionmaker() as db:
        enabled = set(await db.scalars(select(Extension.number).where(Extension.enabled)))
    closed = []
    for mac in macs:
        state = await tftp_window.get_window(redis, mac)
        if state is None or tftp_window.missing(state[0], events, enabled) != []:
            continue
        if await tftp_window.close_window(redis, mac):
            closed.append(mac)
            async with sessionmaker() as db:
                audit(
                    db,
                    "phone.tftp_close",
                    actor="provisioning",
                    target=mac,
                    details={
                        "reason": "registered",
                        "extension": ", ".join(n for n in state[0].numbers if n),
                    },
                )
                await db.commit()
    return closed


async def _watch_phones(redis, ami, sessionmaker) -> None:
    while True:
        try:
            await close_registered_windows(redis, ami, sessionmaker)
        except Exception:
            log.exception("tftp windows: check failed")
        try:
            await phone_refresh.end_old_registrations(redis, ami, sessionmaker)
        except Exception:
            log.exception("old registrations: check failed")
        await asyncio.sleep(WATCH_SECONDS)


def _bind_tftp(host: str, port: int) -> socket.socket | None:
    if not port:
        return None
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((host, port))
    except OSError as exc:
        sock.close()
        log.error("rpbx-prov: TFTP not started, UDP %s on %s: %s", port, host, exc)
        return None
    return sock


def _drop_privileges(user: str = "rpbx") -> None:
    """Started as root (only to bind UDP 69): continue as the unprivileged user."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    import pwd  # Unix only

    entry = pwd.getpwnam(user)
    os.setgroups([])
    os.setgid(entry.pw_gid)
    os.setuid(entry.pw_uid)
    # Root's HOME would stay set; libraries look there (asyncpg for ~/.postgresql).
    os.environ.update(HOME=entry.pw_dir, USER=user, LOGNAME=user)
    if os.getuid() == 0 or os.geteuid() == 0:
        raise SystemExit("rpbx-prov: could not drop root privileges")


async def _serve(settings: Settings, host: str, http_sock: socket.socket, udp_sock) -> None:
    app = create_prov_app(settings)
    config = uvicorn.Config(
        app,
        log_level=settings.log_level,
        proxy_headers=False,
        server_header=False,
        # Request lines hold the phone's token; fetches are in the audit log instead.
        access_log=False,
    )
    server = uvicorn.Server(config)
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    ami = (
        AmiClient(settings.ami_host, settings.ami_port, settings.ami_user, settings.ami_password)
        if settings.ami_password
        else None
    )
    if ami is None:
        log.warning("rpbx-prov: no AMI password; TFTP files close only after 15 minutes")
    moved = asyncio.create_task(_watch_address(settings, sessionmaker, host, server))
    watcher = asyncio.create_task(_watch_phones(redis, ami, sessionmaker))
    try:
        if udp_sock is None:
            await server.serve(sockets=[http_sock])
        else:
            files = TftpFiles(settings, sessionmaker, redis, SecretBox(settings.secret_key))
            await _serve_with_tftp(settings, host, server, sessionmaker, http_sock, udp_sock, files)
    finally:
        moved.cancel()
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher
        await redis.aclose()
        await engine.dispose()


async def _serve_with_tftp(
    settings: Settings,
    host: str,
    server: uvicorn.Server,
    sessionmaker,
    http_sock,
    udp_sock,
    files: "TftpFiles",
) -> None:
    phone_networks = networks.PhoneNetworks(sessionmaker, settings)
    await phone_networks.refresh()
    networks_watcher = asyncio.create_task(phone_networks.watch())
    loop = asyncio.get_running_loop()
    transport, tftp_server = await loop.create_datagram_endpoint(
        lambda: tftp.TftpServer(files, host, phone_networks.allows, on_refused=files.refused),
        sock=udp_sock,
    )
    log.info("rpbx-prov: TFTP on %s:%s", host, udp_sock.getsockname()[1])
    try:
        await server.serve(sockets=[http_sock])
    finally:
        networks_watcher.cancel()
        await tftp_server.close()
        transport.close()


async def _pbx_address(settings: Settings) -> str | None:
    engine = make_engine(settings.database_url)
    try:
        async with make_sessionmaker(engine)() as db:
            return await networks.pbx_address(db, settings)
    finally:
        await engine.dispose()


async def _watch_address(settings: Settings, sessionmaker, host: str, server) -> None:
    """Stop when the PBX's address for phones changes (other phone networks saved in the panel):
    only a new start may bind port 69 again, and Docker starts the container again."""
    while True:
        await asyncio.sleep(WATCH_SECONDS)
        try:
            async with sessionmaker() as db:
                address = await networks.pbx_address(db, settings)
        except (SQLAlchemyError, OSError) as exc:
            log.warning("rpbx-prov: address not checked: %s", exc)
            continue
        if address is not None and address != host:
            log.info("rpbx-prov: the address for phones is now %s: starting again", address)
            server.should_exit = True
            return


def main() -> None:
    """Entry point ``rpbx-prov``: listens only on the PBX address in the phone networks."""
    settings = get_settings()
    configure_logging(settings.log_level)
    host = asyncio.run(_pbx_address(settings))
    if host is None:
        raise SystemExit(
            "rpbx-prov: no local address in the phone networks; set RPBX_PBX_ADDRESS in .env"
        )
    http_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    http_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    http_sock.bind((host, settings.prov_port))
    udp_sock = _bind_tftp(host, settings.tftp_port)
    # For the container's health check (deploy/docker-compose.yml).
    with contextlib.suppress(OSError):
        ADDRESS_FILE.write_text(f"{host}:{settings.prov_port}", encoding="ascii")
    _drop_privileges()
    asyncio.run(_serve(settings, host, http_sock, udp_sock))


if __name__ == "__main__":
    main()

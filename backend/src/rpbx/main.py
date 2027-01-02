"""FastAPI application factory."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import redis.asyncio as aioredis
from fastapi import Depends, FastAPI

from rpbx import __version__
from rpbx.api import (
    asterisk,
    auth,
    backups,
    call_records,
    call_settings,
    certificate,
    extension_setup,
    extensions,
    extensions_csv,
    health,
    host,
    inbound_routes,
    installation,
    menus,
    music,
    names,
    network,
    networks,
    outbound_routes,
    own_voices,
    phone_settings,
    phones,
    prompt_files,
    prompts,
    queues,
    recordings,
    reports,
    ring_groups,
    roles,
    schedules,
    setup,
    sounds,
    status,
    trunks,
    updates,
    users,
    voicemail,
)
from rpbx.asterisk.ami import AmiClient
from rpbx.asterisk.apply import Applier
from rpbx.asterisk.ari import AriClient
from rpbx.backup_jobs import BackupJobs
from rpbx.call_recordings import Folders, Recorder
from rpbx.call_records import retention_loop
from rpbx.cdr import refresh_asterisk_writer
from rpbx.config import Settings, get_settings
from rpbx.crypto import SecretBox
from rpbx.db import make_engine, make_sessionmaker
from rpbx.errors import install_error_handlers
from rpbx.firewall import refresh_loop
from rpbx.log import configure_logging
from rpbx.music import cleanup_loop
from rpbx.networks import expiry_loop
from rpbx.phone_refresh import remember_known_once
from rpbx.queue_voice import first_position_loop
from rpbx.report_slots import ReportSlots
from rpbx.server_state import ServerMonitor
from rpbx.sounds import import_loop
from rpbx.tls import certificate_loop
from rpbx.voicemail import pin_loop


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Clients connect lazily: the app starts even if db/redis are briefly unavailable.
        app.state.engine = make_engine(settings.database_url)
        app.state.sessionmaker = make_sessionmaker(app.state.engine)
        app.state.redis = aioredis.from_url(settings.redis_url, decode_responses=True)
        app.state.report_slots = ReportSlots()
        app.state.applier = None
        app.state.zip_jobs = {}
        # Live status sources (#10); left as None when their passwords are not configured.
        app.state.status_info_source = (
            AriClient(settings.ari_url, settings.ari_user, settings.ari_password, timeout=3.0)
            if settings.ari_password
            else None
        )
        app.state.status_contact_source = (
            AmiClient(
                settings.ami_host, settings.ami_port, settings.ami_user, settings.ami_password
            )
            if settings.ami_password
            else None
        )
        app.state.ami = app.state.status_contact_source
        # The generated configuration is on the data disk (RPBX_DATA_DIR), like everything else.
        app.state.server_monitor = ServerMonitor(settings.asterisk_config_dir)
        if settings.asterisk_config_dir:
            app.state.applier = Applier(
                directory=Path(settings.asterisk_config_dir),
                ari=AriClient(settings.ari_url, settings.ari_user, settings.ari_password),
                redis=app.state.redis,
                sessionmaker=app.state.sessionmaker,
                secret_box=app.state.secret_box,
                settings=settings,
                debounce=settings.asterisk_apply_debounce_seconds,
            )
            app.state.applier.start()
        # Call records: Asterisk may have started before its database role could log in.
        cdr_refresh = None
        if settings.cdr_db_password and settings.ari_password:
            cdr_refresh = asyncio.create_task(
                refresh_asterisk_writer(
                    AriClient(settings.ari_url, settings.ari_user, settings.ari_password)
                )
            )
        first_positions = None
        if app.state.ami:
            first_positions = asyncio.create_task(first_position_loop(app.state.ami))
        known_phones = asyncio.create_task(
            remember_known_once(app.state.sessionmaker, settings, app.state.secret_box)
        )
        cdr_cleanup = asyncio.create_task(retention_loop(app.state.sessionmaker))
        app.state.backups = BackupJobs(settings, app.state.sessionmaker, app.state.secret_box)
        app.state.backups.start()
        networks_expiry = asyncio.create_task(expiry_loop(app.state.sessionmaker))
        firewall = None
        if settings.hostd_socket:
            firewall = asyncio.create_task(refresh_loop(app.state.sessionmaker, settings))
        certificate = None
        if settings.panel_https and settings.tls_dir:
            certificate = asyncio.create_task(certificate_loop(app.state.sessionmaker, settings))
        # Phone recordings (*77) are taken into the sound library.
        recordings = None
        if settings.sounds_dir and settings.recordings_dir:
            recordings = asyncio.create_task(
                import_loop(
                    app.state.sessionmaker,
                    Path(settings.sounds_dir),
                    Path(settings.recordings_dir),
                    lambda: app.state.applier.request() if app.state.applier else None,
                )
            )
        call_recorder = None
        if settings.recordings_dir:
            call_recorder = asyncio.create_task(
                Recorder(
                    Folders(settings.recordings_dir), app.state.sessionmaker, app.state.ami
                ).run()
            )
        music_cleanup = None
        if settings.sounds_dir:
            music_cleanup = asyncio.create_task(
                cleanup_loop(app.state.sessionmaker, Path(settings.sounds_dir))
            )
        # Voicemail PINs changed on phones (handed over through the recordings directory).
        vm_pins = None
        if settings.recordings_dir:
            vm_pins = asyncio.create_task(
                pin_loop(
                    app.state.sessionmaker,
                    Path(settings.recordings_dir),
                    app.state.secret_box,
                    lambda: app.state.applier.request() if app.state.applier else None,
                )
            )
        try:
            yield
        finally:
            if vm_pins:
                vm_pins.cancel()
            if music_cleanup:
                music_cleanup.cancel()
            if call_recorder:  # ends a running ffmpeg too
                call_recorder.cancel()
                await asyncio.gather(call_recorder, return_exceptions=True)
            if recordings:
                recordings.cancel()
            if first_positions:
                first_positions.cancel()
            networks_expiry.cancel()
            if firewall:
                firewall.cancel()
            await app.state.backups.stop()
            if certificate:
                certificate.cancel()
            cdr_cleanup.cancel()
            known_phones.cancel()
            if cdr_refresh:
                cdr_refresh.cancel()
            if app.state.applier:
                await app.state.applier.stop()
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(
        title="RaushPBX API",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.secret_box = SecretBox(settings.secret_key)
    install_error_handlers(app)
    app.include_router(health.router, prefix="/api")
    # Everything else only from the management networks (rpbx.networks).
    gate = [Depends(networks.management_gate)]
    app.include_router(setup.router, prefix="/api", dependencies=gate)
    app.include_router(auth.router, prefix="/api", dependencies=gate)
    # These first: their fixed paths must win over /extensions/{number}.
    app.include_router(extensions_csv.router, prefix="/api", dependencies=gate)
    app.include_router(extension_setup.router, prefix="/api", dependencies=gate)
    app.include_router(extensions.router, prefix="/api", dependencies=gate)
    app.include_router(asterisk.router, prefix="/api", dependencies=gate)
    app.include_router(status.router, prefix="/api", dependencies=gate)
    app.include_router(trunks.router, prefix="/api", dependencies=gate)
    app.include_router(outbound_routes.router, prefix="/api", dependencies=gate)
    app.include_router(call_settings.router, prefix="/api", dependencies=gate)
    app.include_router(inbound_routes.router, prefix="/api", dependencies=gate)
    app.include_router(network.router, prefix="/api", dependencies=gate)
    app.include_router(networks.router, prefix="/api", dependencies=gate)
    app.include_router(networks.access_router, prefix="/api", dependencies=gate)
    app.include_router(certificate.router, prefix="/api", dependencies=gate)
    app.include_router(backups.router, prefix="/api", dependencies=gate)
    app.include_router(call_records.router, prefix="/api", dependencies=gate)
    app.include_router(call_records.settings_router, prefix="/api", dependencies=gate)
    app.include_router(recordings.router, prefix="/api", dependencies=gate)
    app.include_router(reports.router, prefix="/api", dependencies=gate)
    app.include_router(reports.settings_router, prefix="/api", dependencies=gate)
    app.include_router(sounds.router, prefix="/api", dependencies=gate)
    app.include_router(music.router, prefix="/api", dependencies=gate)
    app.include_router(prompts.router, prefix="/api", dependencies=gate)
    app.include_router(prompt_files.router, prefix="/api", dependencies=gate)
    app.include_router(own_voices.router, prefix="/api", dependencies=gate)
    app.include_router(installation.router, prefix="/api", dependencies=gate)
    app.include_router(menus.router, prefix="/api", dependencies=gate)
    app.include_router(schedules.router, prefix="/api", dependencies=gate)
    app.include_router(ring_groups.router, prefix="/api", dependencies=gate)
    app.include_router(queues.router, prefix="/api", dependencies=gate)
    app.include_router(voicemail.router, prefix="/api", dependencies=gate)
    app.include_router(phone_settings.router, prefix="/api", dependencies=gate)
    app.include_router(phones.router, prefix="/api", dependencies=gate)
    app.include_router(host.router, prefix="/api", dependencies=gate)
    app.include_router(updates.router, prefix="/api", dependencies=gate)
    app.include_router(names.router, prefix="/api", dependencies=gate)
    app.include_router(roles.router, prefix="/api", dependencies=gate)
    app.include_router(users.router, prefix="/api", dependencies=gate)
    return app

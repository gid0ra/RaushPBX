"""Application settings, read from environment variables (prefix ``RPBX_``)."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RPBX_", extra="ignore")

    # Bind to loopback only: the panel is reached through an SSH tunnel.
    api_host: str = "127.0.0.1"
    api_port: int = 8481
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    environment: Literal["dev", "test", "prod"] = "dev"
    # Shows a band "Test installation" on every page of the panel. From .env and not from the
    # database, so that a restored copy of real data does not look like the real installation.
    test_installation: bool = False

    # PostgreSQL (rpbx_db) and Redis (rpbx_redis), both on loopback.
    database_url: str = "postgresql+asyncpg://rpbx@127.0.0.1:5482/rpbx"
    redis_url: str = "redis://127.0.0.1:6382/0"
    # Apply pending Alembic migrations before the API starts serving.
    migrate_on_start: bool = True

    # Panel sessions (opaque token in an httpOnly cookie, state in Redis).
    session_idle_minutes: int = 480
    session_absolute_hours: int = 24
    # Always mark the session cookie Secure. Over HTTPS it is marked anyway; through an SSH
    # tunnel to http://127.0.0.1 it must not be, or browsers may drop it.
    cookie_secure: bool = False
    # Panel over HTTPS on the LAN (rpbx.tls): rpbx_api makes the certificate, rpbx_web serves it.
    panel_https: bool = False
    tls_dir: str = ""
    login_max_failures: int = 5
    login_lock_minutes: int = 15

    # Encrypts SIP passwords at rest. Required in production (generated into .env).
    secret_key: str = ""
    # First value of the phone and management networks, until lists are saved in the panel
    # (rpbx.networks), and the PBX's address for phones; empty = found in the phone networks.
    lan_cidr: str = ""
    pbx_address: str = ""
    # Provisioning server for desk phones (rpbx-prov), on pbx_address only.
    prov_port: int = 8485
    prov_requests_per_minute: int = 60
    # TFTP for Cisco 79xx phones (rpbx.tftp), on pbx_address only. 0 = off.
    tftp_port: int = 69
    # Firmware files for Cisco 79xx phones, served over TFTP as they are. Empty = none.
    tftp_dir: str = ""
    # Allowed extension numbers.
    extension_min: int = 1000
    extension_max: int = 1999

    # Generated Asterisk config (#8). Empty directory = generator off (tests, CI without Asterisk).
    asterisk_config_dir: str = ""
    ari_url: str = "http://127.0.0.1:8482/ari"
    ari_user: str = "rpbx"
    ari_password: str = ""
    # Wait this long after a change before applying, so bursts become one reload.
    asterisk_apply_debounce_seconds: float = 2.0

    # AMI on loopback: PJSIP contact status for the dashboard (#10). Empty password = not used.
    ami_host: str = "127.0.0.1"
    ami_port: int = 8483
    ami_user: str = "rpbx"
    ami_password: str = ""
    # Status answers are cached this long in Redis.
    status_cache_seconds: float = 5.0

    # Asked only when an admin presses "Detect" for the public (NAT) address.
    stun_server: str = "stun.l.google.com:19302"
    # Password of the insert-only database role Asterisk writes call records with (rpbx_cdr).
    cdr_db_password: str = ""

    # Sound library (#62): files written here are played by Asterisk (mounted read-only there).
    # Empty = uploads off (tests without storage).
    sounds_dir: str = ""
    # Voice packages of the system prompts, part of the image (rpbx.voices). Empty = English only.
    voices_dir: str = ""
    # Ready-made hold music, part of the image (rpbx.ready_music). Empty = none.
    music_dir: str = ""
    # Recordings made on a phone (*77), written by Asterisk and taken in by the API.
    recordings_dir: str = ""
    # Voicemail messages: Asterisk's spool voicemail directory, mounted read-only. Empty = off.
    voicemail_dir: str = ""

    # Encrypted backups (rpbx.backup). Empty or not writable = no backups.
    backup_dir: str = ""

    # Socket of the optional host service (rpbx.hostd). Empty or missing = its functions are off.
    hostd_socket: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()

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

    # PostgreSQL (rpbx_db) and Redis (rpbx_redis), both on loopback.
    database_url: str = "postgresql+asyncpg://rpbx@127.0.0.1:5482/rpbx"
    redis_url: str = "redis://127.0.0.1:6382/0"
    # Apply pending Alembic migrations before the API starts serving.
    migrate_on_start: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()

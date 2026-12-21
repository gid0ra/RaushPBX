"""FastAPI application factory."""

from fastapi import FastAPI

from rpbx import __version__
from rpbx.api import health
from rpbx.config import Settings, get_settings
from rpbx.log import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="RaushPBX API",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.include_router(health.router, prefix="/api")
    return app

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import text

from rpbx import __version__

router = APIRouter(tags=["health"])
log = logging.getLogger(__name__)

CHECK_TIMEOUT_S = 2.0

CheckState = Literal["ok", "error"]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    checks: dict[str, CheckState]


async def check_db(request: Request) -> None:
    async with request.app.state.engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def check_redis(request: Request) -> None:
    if not await request.app.state.redis.ping():
        raise RuntimeError("redis ping failed")


CHECKS = {"db": check_db, "redis": check_redis}


async def _run(name: str, request: Request) -> CheckState:
    checks = getattr(request.app.state, "health_checks", CHECKS)
    try:
        await asyncio.wait_for(checks[name](request), CHECK_TIMEOUT_S)
        return "ok"
    except Exception as exc:  # any failure means "not healthy"; details go to the log only
        log.warning("health check %s failed: %r", name, exc)
        return "error"


@router.get(
    "/health",
    response_model=Health,
    summary="Health of the API and its dependencies",
    responses={503: {"model": Health, "description": "A dependency is unavailable"}},
)
async def health(request: Request, response: Response) -> Health:
    names = list(CHECKS)
    results = await asyncio.gather(*(_run(n, request) for n in names))
    checks = dict(zip(names, results, strict=True))
    ok = all(v == "ok" for v in checks.values())
    if not ok:
        response.status_code = 503
    return Health(status="ok" if ok else "degraded", version=__version__, checks=checks)

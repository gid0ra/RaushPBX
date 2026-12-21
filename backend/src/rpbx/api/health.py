from fastapi import APIRouter
from pydantic import BaseModel

from rpbx import __version__

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: str
    version: str


@router.get("/health", response_model=Health, summary="Liveness check")
async def health() -> Health:
    return Health(status="ok", version=__version__)

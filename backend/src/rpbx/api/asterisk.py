from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from rpbx.asterisk.apply import Applier, ApplyBusy, ApplyFailed
from rpbx.auth.deps import require
from rpbx.errors import AppError
from rpbx.models import User

router = APIRouter(prefix="/asterisk", tags=["asterisk"])

Admin = Annotated[User, Depends(require("system.settings"))]


class ApplyOut(BaseModel):
    status: Literal["applied", "unchanged"]
    extensions: int
    trunks: int = 0


def request_apply(request: Request) -> None:
    """Schedule a debounced apply after a committed extension change (no-op when disabled)."""
    applier: Applier | None = getattr(request.app.state, "applier", None)
    if applier:
        applier.request()


@router.post(
    "/apply",
    response_model=ApplyOut,
    summary="Write the Asterisk config from the database and reload Asterisk now (admin)",
)
async def apply_now(
    request: Request,
    user: Admin,
    force: Annotated[bool, Query(description="Reload even if the files did not change")] = False,
) -> ApplyOut:
    applier: Applier | None = getattr(request.app.state, "applier", None)
    if applier is None:
        raise AppError(503, "asterisk.not_configured", "Asterisk config generator is disabled")
    try:
        result = await applier.apply(actor=user, force=force)
    except ApplyBusy as exc:
        raise AppError(409, "asterisk.apply_busy", "Another apply is running, retry") from exc
    except ApplyFailed as exc:
        code = "asterisk.apply_rolled_back" if exc.rolled_back else "asterisk.apply_failed"
        raise AppError(502, code, f"Asterisk reload failed: {exc}") from exc
    return ApplyOut(status=result.status, extensions=result.extensions, trunks=result.trunks)

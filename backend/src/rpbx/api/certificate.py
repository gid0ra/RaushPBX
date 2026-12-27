"""The certificate of the panel over HTTPS (admin changes, viewer reads)."""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import tls
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, require_admin, require_viewer
from rpbx.config import Settings
from rpbx.deps import get_session as get_db
from rpbx.errors import AppError
from rpbx.models import User

router = APIRouter(prefix="/settings/certificate", tags=["settings"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require_viewer)]
Admin = Annotated[User, Depends(require_admin)]
Pem = Annotated[str, Field(min_length=1, max_length=tls.MAX_PEM)]
Problem = Literal[
    "address_changed", "name_changed", "own_expired", "own_expires", "own_address", "missing"
]


class CertificateOut(BaseModel):
    https: bool = Field(description="RPBX_PANEL_HTTPS; without it nothing else here counts")
    own: bool = Field(default=False, description="An uploaded certificate is in use")
    names: list[str] = []
    addresses: list[str] = []
    not_after: datetime | None = None
    fingerprint: str | None = Field(default=None, description="SHA-256")
    ca_fingerprint: str | None = Field(default=None, description="SHA-256 of the device's CA")
    device_name: str | None = None
    device_addresses: list[str] = []
    problems: list[Problem] = []


class OwnIn(BaseModel):
    certificate: Pem = Field(description="PEM: the certificate, then the chain")
    key: Pem = Field(description="PEM private key without a pass phrase")


def _folder(settings: Settings) -> Path:
    if not settings.panel_https or not settings.tls_dir:
        raise AppError(409, "certificate.https_off", "The panel is not served over HTTPS")
    return Path(settings.tls_dir)


async def _state(db: AsyncSession, settings: Settings) -> CertificateOut:
    if not settings.panel_https or not settings.tls_dir:
        return CertificateOut(https=False)
    who = await tls.identity(db, settings)
    status = await asyncio.to_thread(tls.status, Path(settings.tls_dir), who)
    device = {"device_name": who.name, "device_addresses": [str(a) for a in who.addresses]}
    if status is None:
        return CertificateOut(https=True, problems=["missing"], **device)
    return CertificateOut(https=True, **device, **vars(status))


async def _refresh(db: AsyncSession, settings: Settings, *, new_ca: bool = False) -> None:
    who = await tls.identity(db, settings)
    await asyncio.to_thread(tls.refresh, _folder(settings), who, new_ca=new_ca)


@router.get("", response_model=CertificateOut, summary="The panel's certificate")
async def get_certificate(request: Request, db: Db, _user: Viewer) -> CertificateOut:
    return await _state(db, request.app.state.settings)


@router.get("/ca", summary="Download the device's CA certificate, to trust it on a computer")
async def download_ca(request: Request, _user: Viewer) -> Response:
    try:
        data = (_folder(request.app.state.settings) / "ca" / "ca.pem").read_bytes()
    except OSError:
        raise AppError(404, "certificate.missing", "There is no certificate yet") from None
    return Response(
        data,
        media_type="application/x-x509-ca-cert",
        headers={"Content-Disposition": 'attachment; filename="raushpbx-ca.crt"'},
    )


@router.post(
    "/new-ca",
    response_model=CertificateOut,
    summary="Make a new CA for the device's present name and addresses (admin)",
)
async def new_ca(request: Request, db: Db, user: Admin) -> CertificateOut:
    settings = request.app.state.settings
    _folder(settings)
    audit(db, "certificate.new_ca", actor=user, target="certificate", ip=client_ip(request))
    await db.commit()
    await _refresh(db, settings, new_ca=True)
    return await _state(db, settings)


@router.put("/own", response_model=CertificateOut, summary="Use an own certificate (admin)")
async def put_own(body: OwnIn, request: Request, db: Db, user: Admin) -> CertificateOut:
    settings = request.app.state.settings
    folder = _folder(settings)
    data = await asyncio.to_thread(tls.check_own, body.certificate, body.key, folder)
    await asyncio.to_thread(tls.store_own, folder, data)
    await _refresh(db, settings)
    state = await _state(db, settings)
    audit(
        db,
        "certificate.own_uploaded",
        actor=user,
        target="certificate",
        ip=client_ip(request),
        details={"fingerprint": state.fingerprint, "names": state.names},
    )
    await db.commit()
    return state


@router.delete(
    "/own", response_model=CertificateOut, summary="Go back to the device's certificate (admin)"
)
async def delete_own(request: Request, db: Db, user: Admin) -> CertificateOut:
    settings = request.app.state.settings
    folder = _folder(settings)
    await asyncio.to_thread(tls.store_own, folder, None)
    await _refresh(db, settings)
    audit(db, "certificate.own_removed", actor=user, target="certificate", ip=client_ip(request))
    await db.commit()
    return await _state(db, settings)

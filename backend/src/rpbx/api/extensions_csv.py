"""CSV import/export for extensions. Registered before the /{number} routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import csv_io, voicemail
from rpbx.api.asterisk import request_apply
from rpbx.audit import audit
from rpbx.auth.deps import client_ip, need, require
from rpbx.deps import get_session as get_db
from rpbx.extensions import departments, new_sip_password, same_department
from rpbx.models import Extension, User

router = APIRouter(prefix="/extensions", tags=["extensions"])

Db = Annotated[AsyncSession, Depends(get_db)]
Viewer = Annotated[User, Depends(require("extensions.view"))]
Admin = Annotated[User, Depends(require("extensions.manage"))]

CSV_MEDIA = "text/csv; charset=utf-8"


class RowErrorOut(BaseModel):
    row: int
    field: str
    code: str
    message: str


class ImportReport(BaseModel):
    dry_run: bool
    total_rows: int
    valid_rows: int
    created: int
    errors: list[RowErrorOut]


def _csv_response(body: str, filename: str) -> Response:
    return Response(
        content=body.encode("utf-8"),
        media_type=CSV_MEDIA,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/import/template", summary="Download the CSV import template")
async def import_template(_user: Viewer) -> Response:
    return _csv_response(csv_io.TEMPLATE, "extensions-template.csv")


@router.post(
    "/import",
    response_model=ImportReport,
    summary="Import extensions from CSV (admin). dry_run=true only validates.",
    responses={422: {"model": ImportReport, "description": "Validation failed, nothing saved"}},
)
async def import_extensions(
    request: Request,
    db: Db,
    user: Admin,
    file: Annotated[UploadFile, File(description="UTF-8 CSV file")],
    dry_run: Annotated[bool, Query()] = True,
):
    settings = request.app.state.settings
    text = csv_io.decode(await file.read(csv_io.MAX_BYTES + 1))
    parsed = csv_io.parse(text, settings.extension_min, settings.extension_max)

    numbers = [r.number for r in parsed.rows]
    existing = set(
        (await db.scalars(select(Extension.number).where(Extension.number.in_(numbers)))).all()
    )
    errors = parsed.errors + [
        csv_io.RowError(r.row, "number", "extension.exists", f"Extension {r.number} already exists")
        for r in parsed.rows
        if r.number in existing
    ]
    errors.sort(key=lambda e: (e.row, e.field))
    total = len(parsed.rows) + len({e.row for e in parsed.errors})
    valid = [r for r in parsed.rows if r.number not in existing]

    report = ImportReport(
        dry_run=dry_run,
        total_rows=total,
        valid_rows=len(valid),
        created=0,
        errors=[RowErrorOut(**e.__dict__) for e in errors],
    )
    if errors and not dry_run:
        return JSONResponse(status_code=422, content=report.model_dump())
    if dry_run:
        return report

    box = request.app.state.secret_box
    for r in valid:
        voicemail.purge_mailbox(request.app.state.settings.voicemail_dir, r.number)
    known = await departments(db)
    for r in valid:
        department = same_department(r.department, known)
        if department and department not in known:
            known.append(department)
        db.add(
            Extension(
                number=r.number,
                display_name=r.display_name,
                department=department,
                secret_enc=box.encrypt(r.password or new_sip_password()),
                enabled=r.enabled,
                call_waiting=r.call_waiting,
            )
        )
    audit(
        db,
        "extension.import",
        actor=user,
        ip=client_ip(request),
        details={"count": len(valid), "file": (file.filename or "")[:100]},
    )
    await db.commit()
    request_apply(request)
    report.created = len(valid)
    return report


@router.get(
    "/export", summary="Export extensions as CSV (passwords need the right to see them, audited)"
)
async def export_extensions(
    request: Request,
    db: Db,
    user: Viewer,
    include_secrets: Annotated[bool, Query()] = False,
) -> Response:
    if include_secrets:
        need(user, "extensions.secrets")
    exts = (await db.scalars(select(Extension).order_by(Extension.number))).all()
    box = request.app.state.secret_box
    rows = [
        [
            e.number,
            e.display_name,
            box.decrypt(e.secret_enc) if include_secrets else "",
            "true" if e.enabled else "false",
            e.call_waiting,
            e.department,
        ]
        for e in exts
    ]
    if include_secrets:
        audit(
            db,
            "extension.export_secrets",
            actor=user,
            ip=client_ip(request),
            details={"count": len(rows)},
        )
        await db.commit()
    return _csv_response(csv_io.render(rows, csv_io.COLUMNS), "extensions.csv")

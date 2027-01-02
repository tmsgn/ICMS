"""Dorm officer routes (``/dorm``). Every route uses require_roles(ROLE_ADMIN, ROLE_DORM_OFFICER)."""

from __future__ import annotations

import io
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.imports import (
    PreviewExpiredError,
    UploadLimitError,
    cancel_preview,
    confirm_preview,
    create_preview,
)
from app.core.imports import ImportBatch
from app.core.roles import ROLE_ADMIN, ROLE_DORM_OFFICER, require_roles
from app.core.security import CurrentUser

from . import inventory, proctors
from .importers import INVENTORY_COLUMNS, DormInventoryImporter, inventory_conflicts
from .schemas import AvailabilityPatch, DormNotFound, DormStateError, ProctorCreate, ProctorUpdate, raise_http

router = APIRouter(prefix="/dorm", tags=["dorm"])
officer = require_roles(ROLE_ADMIN, ROLE_DORM_OFFICER)
INVENTORY_KIND = DormInventoryImporter.kind
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ------------------------------------------------------------------ inventory


@router.get("/blocks")
def get_blocks(_user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return inventory.list_blocks(db)


@router.get("/inventory/template")
def inventory_template(_user: CurrentUser = Depends(officer)) -> StreamingResponse:
    wb = Workbook()
    ws = wb.active
    ws.title = "inventory"
    ws.append(list(INVENTORY_COLUMNS))
    ws.append(["B12", "Block 12", "M", "204", "2", 6, "yes"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type=XLSX,
                             headers={"Content-Disposition": 'attachment; filename="dorm_inventory_template.xlsx"'})


@router.post("/inventory/import/preview")
async def inventory_preview(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw = await file.read()
    try:
        result = create_preview(db, kind=INVENTORY_KIND, file_bytes=raw,
                                filename=file.filename or "", uploaded_by=user.id)
    except UploadLimitError as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    # Move rows that conflict with stored inventory from valid_rows into errors.
    batch = db.get(ImportBatch, result["batch_id"])
    valid = list((batch.preview_payload or {}).get("valid_rows", []))
    conflicts = inventory_conflicts(db, valid)
    if conflicts:
        bad_rows = {c.row for c in conflicts}
        valid = [r for r in valid if int(r.get("_row", 0)) not in bad_rows]
        result["errors"] = sorted([*result["errors"], *(c.as_dict() for c in conflicts)],
                                  key=lambda e: (e["row"], e["column"]))
        diff = DormInventoryImporter().diff(db, valid)
        counts = {
            **result["counts"],
            "valid_rows": len(valid),
            "error_rows": len({e["row"] for e in result["errors"]}),
            "error_count": len(result["errors"]),
            "new": diff["new"], "updated": diff["updated"], "unchanged": diff["unchanged"],
        }
        result["counts"] = counts
        result["changed_values"] = diff["changed_values"]
        batch.preview_payload = {"valid_rows": valid}
        batch.counts = counts
        db.commit()
    return result


@router.post("/inventory/import/{batch_id}/confirm")
def inventory_confirm(
    batch_id: int,
    allow_delete: bool = Query(default=False),
    user: CurrentUser = Depends(officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return confirm_preview(db, batch_id=batch_id, actor_id=user.id,
                               allow_delete=allow_delete, expected_kind=INVENTORY_KIND)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except PreviewExpiredError as exc:
        raise HTTPException(status.HTTP_410_GONE, str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/inventory/import/{batch_id}/cancel")
def inventory_cancel(
    batch_id: int,
    user: CurrentUser = Depends(officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return cancel_preview(db, batch_id=batch_id, actor_id=user.id, expected_kind=INVENTORY_KIND)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.patch("/rooms/{room_id}")
def patch_room(room_id: int, body: AvailabilityPatch, user: CurrentUser = Depends(officer),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        room = inventory.set_room_available(db, room_id, body.is_available, user.id)
    except (DormNotFound, DormStateError) as exc:
        raise_http(exc)
    return {"id": room.id, "code": room.code, "is_available": room.is_available}


@router.patch("/beds/{bed_id}")
def patch_bed(bed_id: int, body: AvailabilityPatch, user: CurrentUser = Depends(officer),
              db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        bed = inventory.set_bed_available(db, bed_id, body.is_available, user.id)
    except (DormNotFound, DormStateError) as exc:
        raise_http(exc)
    return {"id": bed.id, "label": bed.label, "is_available": bed.is_available}


# ------------------------------------------------------------------ proctor accounts


def _proctor_out(db: Session, user_id: int) -> dict[str, Any]:
    return proctors.list_proctors(db, user_id=user_id)[0]


def _proctor_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except proctors.ProctorError as exc:
        db = args[0]
        db.rollback()
        code = status.HTTP_409_CONFLICT if exc.duplicate else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise HTTPException(code, str(exc)) from exc
    except DormNotFound as exc:
        raise_http(exc)


@router.get("/proctors")
def get_proctors(_user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return proctors.list_proctors(db)


@router.post("/proctors", status_code=status.HTTP_201_CREATED)
def post_proctor(body: ProctorCreate, user: CurrentUser = Depends(officer),
                 db: Session = Depends(get_db)) -> dict[str, Any]:
    created, password = _proctor_call(
        proctors.create_proctor, db, username=body.username, full_name=body.full_name,
        phone=body.phone, block_ids=body.block_ids, actor_id=user.id)
    return {"proctor": _proctor_out(db, created.id), "temporary_password": password}


@router.patch("/proctors/{user_id}")
def patch_proctor(user_id: int, body: ProctorUpdate, user: CurrentUser = Depends(officer),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    sent = body.model_fields_set
    kwargs: dict[str, Any] = {"block_ids": body.block_ids, "actor_id": user.id}
    if "full_name" in sent:
        kwargs["full_name"] = body.full_name
    if "phone" in sent:
        kwargs["phone"] = body.phone
    _proctor_call(proctors.update_proctor, db, user_id, **kwargs)
    return _proctor_out(db, user_id)


@router.post("/proctors/{user_id}/reset-password")
def reset_proctor(user_id: int, user: CurrentUser = Depends(officer),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"temporary_password": _proctor_call(proctors.reset_proctor_password, db, user_id, actor_id=user.id)}


@router.post("/proctors/{user_id}/deactivate")
def deactivate_proctor(user_id: int, user: CurrentUser = Depends(officer),
                       db: Session = Depends(get_db)) -> dict[str, Any]:
    _proctor_call(proctors.set_proctor_active, db, user_id, active=False, actor_id=user.id)
    return _proctor_out(db, user_id)


@router.post("/proctors/{user_id}/reactivate")
def reactivate_proctor(user_id: int, user: CurrentUser = Depends(officer),
                       db: Session = Depends(get_db)) -> dict[str, Any]:
    _proctor_call(proctors.set_proctor_active, db, user_id, active=True, actor_id=user.id)
    return _proctor_out(db, user_id)

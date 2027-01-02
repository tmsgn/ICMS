"""Dorm officer routes (``/dorm``). Every route uses require_roles(ROLE_ADMIN, ROLE_DORM_OFFICER)."""

from __future__ import annotations

import io
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
from app.core.students import Student

from . import cycles, exports, inventory, proctors, service, verification
from .importers import (
    INVENTORY_COLUMNS,
    STUDENT_COLUMNS,
    DormInventoryImporter,
    DormStudentsImporter,
    inventory_conflicts,
)
from .models import EDITABLE_STATUSES, DormCycleStudent
from .schemas import (
    AvailabilityPatch,
    CycleCreate,
    DormNotFound,
    DormStateError,
    ProctorCreate,
    ProctorUpdate,
    StudentBed,
    StudentRef,
    SwapBody,
    raise_http,
)

router = APIRouter(prefix="/dorm", tags=["dorm"])
officer = require_roles(ROLE_ADMIN, ROLE_DORM_OFFICER)
INVENTORY_KIND = DormInventoryImporter.kind
STUDENTS_KIND = DormStudentsImporter.kind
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


# ------------------------------------------------------------------ cycles and the student list


def _cycle(db: Session, cycle_id: int):
    try:
        return cycles.get_cycle(db, cycle_id)
    except DormNotFound as exc:
        raise_http(exc)


def _dorm_call(db: Session, fn, *args, **kwargs):
    """Run a service call, mapping dorm errors to 404/409 and rolling back on refusal."""
    try:
        return fn(*args, **kwargs)
    except (DormNotFound, DormStateError) as exc:
        db.rollback()
        raise_http(exc)
    except IntegrityError as exc:  # another officer changed the same rows at the same moment
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Someone else changed this at the same time; reload and try again.") from exc


@router.get("/cycles")
def get_cycles(_user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return cycles.list_cycles(db)


@router.post("/cycles", status_code=status.HTTP_201_CREATED)
def post_cycle(body: CycleCreate, user: CurrentUser = Depends(officer),
               db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        cycle = cycles.create_cycle(db, name=body.name, academic_year=body.academic_year,
                                    semester=body.semester, actor_id=user.id)
    except DormStateError as exc:
        raise_http(exc)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return cycles.serialize_cycle(db, cycle)


@router.get("/cycles/{cycle_id}")
def get_one_cycle(cycle_id: int, _user: CurrentUser = Depends(officer),
                  db: Session = Depends(get_db)) -> dict[str, Any]:
    return cycles.serialize_cycle(db, _cycle(db, cycle_id))


@router.patch("/cycles/{cycle_id}/settings")
def patch_cycle_settings(cycle_id: int, body: cycles.CycleSettings, user: CurrentUser = Depends(officer),
                         db: Session = Depends(get_db)) -> dict[str, Any]:
    cycle = _cycle(db, cycle_id)
    changes = body.model_dump(include=body.model_fields_set)
    _dorm_call(db, cycles.update_settings, db, cycle, changes, actor_id=user.id)
    return cycles.serialize_cycle(db, cycle)


@router.get("/cycles/{cycle_id}/students")
def get_cycle_students(cycle_id: int, _user: CurrentUser = Depends(officer),
                       db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    cycle = _cycle(db, cycle_id)
    rows = db.execute(select(DormCycleStudent, Student).join(Student, Student.id == DormCycleStudent.student_pk)
                      .where(DormCycleStudent.cycle_id == cycle.id)).all()
    out = [{"cycle_student_id": cs.id, "student_id": st.student_id, "full_name": st.full_name, "sex": cs.sex,
            "batch": cs.batch, "department": cs.department, "status": cs.status} for cs, st in rows]
    return sorted(out, key=lambda s: s["student_id"])


@router.get("/students/template")
def students_template(_user: CurrentUser = Depends(officer)) -> StreamingResponse:
    wb = Workbook()
    ws = wb.active
    ws.title = "students"
    ws.append(list(STUDENT_COLUMNS))
    ws.append(["BDU1601234", "Abebe Kebede", "M", "2016", "Software Engineering", "regular"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(buf, media_type=XLSX,
                             headers={"Content-Disposition": 'attachment; filename="dorm_students_template.xlsx"'})


def _cycle_batch(db: Session, cycle_id: int, batch_id: int) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if (batch is None or batch.kind != STUDENTS_KIND
            or int((batch.preview_payload or {}).get("cycle_id", -1)) != cycle_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Import batch {batch_id} not found for this cycle.")
    return batch


@router.post("/cycles/{cycle_id}/students/import/preview")
async def students_preview(cycle_id: int, file: UploadFile = File(...), user: CurrentUser = Depends(officer),
                           db: Session = Depends(get_db)) -> dict[str, Any]:
    cycle = _cycle(db, cycle_id)
    if cycle.status not in EDITABLE_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This cycle is {cycle.status}; its student list can't change.")
    raw = await file.read()
    try:
        result = create_preview(db, kind=STUDENTS_KIND, file_bytes=raw,
                                filename=file.filename or "", uploaded_by=user.id)
    except UploadLimitError as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    batch = db.get(ImportBatch, result["batch_id"])
    batch.preview_payload = {**(batch.preview_payload or {}), "cycle_id": cycle.id, "preview_status": cycle.status}
    db.commit()
    return {**result, "cycle_id": cycle.id, "resets_allocation": cycle.status == "generated"}


@router.post("/cycles/{cycle_id}/students/import/{batch_id}/confirm")
def students_confirm(cycle_id: int, batch_id: int, user: CurrentUser = Depends(officer),
                     db: Session = Depends(get_db)) -> dict[str, Any]:
    _cycle(db, cycle_id)
    batch = db.get(ImportBatch, batch_id)
    if batch is not None and batch.kind == STUDENTS_KIND and batch.status != "preview":
        # committed/cancelled/expired batches no longer carry their cycle; core answers 409/410
        pass
    else:
        _cycle_batch(db, cycle_id, batch_id)
    try:
        return confirm_preview(db, batch_id=batch_id, actor_id=user.id, expected_kind=STUDENTS_KIND)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except PreviewExpiredError as exc:
        raise HTTPException(status.HTTP_410_GONE, str(exc)) from exc
    except ValueError as exc:  # includes DormStateError
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/cycles/{cycle_id}/students/import/{batch_id}/cancel")
def students_cancel(cycle_id: int, batch_id: int, user: CurrentUser = Depends(officer),
                    db: Session = Depends(get_db)) -> dict[str, Any]:
    _cycle(db, cycle_id)
    batch = db.get(ImportBatch, batch_id)
    if not (batch is not None and batch.kind == STUDENTS_KIND and batch.status != "preview"):
        _cycle_batch(db, cycle_id, batch_id)
    try:
        return cancel_preview(db, batch_id=batch_id, actor_id=user.id, expected_kind=STUDENTS_KIND)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


# ------------------------------------------------------------------ allocation runs and review


@router.post("/cycles/{cycle_id}/generate")
def generate(cycle_id: int, user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> dict[str, Any]:
    cycle = _cycle(db, cycle_id)
    return _dorm_call(db, service.run_generation, db, cycle, actor_id=user.id)


@router.get("/cycles/{cycle_id}/allocation")
def allocation_view(cycle_id: int, _user: CurrentUser = Depends(officer),
                    db: Session = Depends(get_db)) -> dict[str, Any]:
    return service.build_allocation_view(db, _cycle(db, cycle_id))


@router.get("/cycles/{cycle_id}/unplaced")
def unplaced(cycle_id: int, _user: CurrentUser = Depends(officer),
             db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return service.list_unplaced(db, _cycle(db, cycle_id))


@router.post("/cycles/{cycle_id}/move")
def move(cycle_id: int, body: StudentBed, user: CurrentUser = Depends(officer),
         db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.move_student, db, _cycle(db, cycle_id), cycle_student_id=body.cycle_student_id,
                      bed_id=body.bed_id, actor_id=user.id)


@router.post("/cycles/{cycle_id}/swap")
def swap(cycle_id: int, body: SwapBody, user: CurrentUser = Depends(officer),
         db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.swap_students, db, _cycle(db, cycle_id), first_id=body.first_id,
                      second_id=body.second_id, actor_id=user.id)


@router.post("/cycles/{cycle_id}/unassign")
def unassign(cycle_id: int, body: StudentRef, user: CurrentUser = Depends(officer),
             db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.unassign_student, db, _cycle(db, cycle_id),
                      cycle_student_id=body.cycle_student_id, actor_id=user.id)


@router.post("/cycles/{cycle_id}/assign")
def assign(cycle_id: int, body: StudentBed, user: CurrentUser = Depends(officer),
           db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.assign_student, db, _cycle(db, cycle_id), cycle_student_id=body.cycle_student_id,
                      bed_id=body.bed_id, actor_id=user.id)


# ------------------------------------------------------------------ lifecycle


@router.post("/cycles/{cycle_id}/approve")
def approve(cycle_id: int, user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.approve_cycle, db, _cycle(db, cycle_id), actor_id=user.id)


@router.post("/cycles/{cycle_id}/reopen")
def reopen(cycle_id: int, user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.reopen_cycle, db, _cycle(db, cycle_id), actor_id=user.id)


@router.post("/cycles/{cycle_id}/publish")
def publish(cycle_id: int, close_previous: bool = Query(default=False), user: CurrentUser = Depends(officer),
            db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.publish_cycle, db, _cycle(db, cycle_id), actor_id=user.id,
                      close_previous=close_previous)


@router.post("/cycles/{cycle_id}/close")
def close(cycle_id: int, user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _dorm_call(db, service.close_cycle, db, _cycle(db, cycle_id), actor_id=user.id)


# ------------------------------------------------------------------ verification progress and exports


@router.get("/cycles/{cycle_id}/verification-progress")
def verification_progress(cycle_id: int, _user: CurrentUser = Depends(officer),
                          db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return verification.verification_progress(db, _cycle(db, cycle_id))


def _exportable(db: Session, cycle_id: int):
    cycle = _cycle(db, cycle_id)
    if cycle.status not in ("approved", "published"):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"This cycle is {cycle.status}; exports are ready once it is approved.")
    return cycle


def _download(content: bytes, filename: str, media_type: str) -> Response:
    return Response(content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/cycles/{cycle_id}/export/portal")
def export_portal(cycle_id: int, _user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> Response:
    cycle = _exportable(db, cycle_id)
    return _download(exports.export_portal_xlsx(db, cycle), f"dorm-portal-{cycle.id}.xlsx", XLSX)


@router.get("/cycles/{cycle_id}/export/unplaced")
def export_unplaced(cycle_id: int, _user: CurrentUser = Depends(officer), db: Session = Depends(get_db)) -> Response:
    cycle = _exportable(db, cycle_id)
    return _download(exports.export_unplaced_xlsx(db, cycle), f"dorm-unplaced-{cycle.id}.xlsx", XLSX)


@router.get("/cycles/{cycle_id}/export/notice-board")
def export_notice_board(cycle_id: int, _user: CurrentUser = Depends(officer),
                        db: Session = Depends(get_db)) -> Response:
    cycle = _exportable(db, cycle_id)
    return _download(exports.export_notice_board_pdf(db, cycle), f"dorm-notice-board-{cycle.id}.pdf",
                     "application/pdf")

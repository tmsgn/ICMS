"""Officer FastAPI routes for the timetable module (T5).

Every route requires ``timetable_officer`` or ``admin``.
Generation runs in a background thread (never inside the request) with
database-persisted job status (queued -> running -> done | failed | cancelled).
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import log_audit
from app.core.config import settings as core_settings
from app.core.db import get_db
from app.core.imports import (
    ImportBatch,
    PreviewExpiredError,
    UploadLimitError,
    cleanup_expired_previews,
    validate_upload,
)
from app.core.roles import ROLE_ADMIN, ROLE_TIMETABLE_OFFICER, require_roles
from app.core.security import CurrentUser

from .engine.adjust import move_session, swap_sessions
from .engine.exam import solve_exams, validate_exams
from .engine.keys import normalize_key
from .engine.seeding import draw_seed
from .engine.solver import SolveOptions, solve
from .engine.validator import validate
from .engine.versions import version_metrics
from .exam_export import export_exam_excel, export_exam_pdf
from .export import ExportOptions, ExportRefused, export_excel, export_pdf
from .importer import read_workbook
from .importers import upsert_import_data_into_term
from .models import (
    TTExam,
    TTExamInvigilator,
    TTExamSlot,
    TTGenerationJob,
    TTSection,
    TTTerm,
    TTVersion,
    TTViolation,
)
from .repository import (
    load_exam_version_placements,
    load_term_exam_data,
    load_term_import_data,
    load_version_placements,
    publish_version,
    replace_version_placements,
    save_exam_version,
    save_solver_version,
    unpublish_version,
)
from .template import template_bytes

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MIME = "application/pdf"

router = APIRouter(prefix="/timetable", tags=["timetable"])
_officer = require_roles(ROLE_TIMETABLE_OFFICER, ROLE_ADMIN)

# Active cancel events keyed by job_id (in-process signaling for running worker threads)
_CANCEL_EVENTS: dict[int, threading.Event] = {}
_CANCEL_LOCK = threading.Lock()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ schemas


class CreateTermRequest(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    academic_year: str = ""
    semester: str = ""
    working_days: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    default_settings: dict[str, Any] = Field(default_factory=dict)


class GenerateRequest(BaseModel):
    time_limit_seconds: int | None = None
    random_seed: int | None = None


class MoveRequest(BaseModel):
    session_code: str
    occurrence: int = 0
    day: int
    start_block: str
    room_code: str


class SwapRequest(BaseModel):
    first_session_code: str
    first_occurrence: int = 0
    second_session_code: str
    second_occurrence: int = 0


class ExamSlotIn(BaseModel):
    code: str
    label: str
    sort_order: int = 0


class ExamInvigilatorIn(BaseModel):
    name: str
    available_days: list[str] = Field(default_factory=list)


class ExamItemIn(BaseModel):
    code: str
    course_code: str
    course_name: str
    section_codes: list[str]
    common_group: str = ""
    invigilators: list[str] = Field(default_factory=list)
    min_capacity: int = 1


class ExamSetupRequest(BaseModel):
    exam_days: list[str] = Field(default_factory=lambda: ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"])
    slots: list[ExamSlotIn]
    invigilators: list[ExamInvigilatorIn] = Field(default_factory=list)
    exams: list[ExamItemIn]


# ------------------------------------------------------------------ template & terms


@router.get("/template")
def download_template(_user: CurrentUser = Depends(_officer)) -> Response:
    return Response(
        content=template_bytes(),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": 'attachment; filename="timetable_template.xlsx"'},
    )


@router.post("/terms", status_code=status.HTTP_201_CREATED)
def create_term(
    payload: CreateTermRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.scalar(select(TTTerm).where(TTTerm.name == payload.name.strip()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Term '{payload.name}' already exists.",
        )
    term = TTTerm(
        name=payload.name.strip(),
        academic_year=payload.academic_year.strip(),
        semester=payload.semester.strip(),
        working_days=list(payload.working_days),
        default_settings=dict(payload.default_settings),
        created_by=user.id,
    )
    db.add(term)
    db.commit()
    db.refresh(term)
    return {
        "id": term.id,
        "name": term.name,
        "academic_year": term.academic_year,
        "semester": term.semester,
        "working_days": term.working_days,
    }


@router.get("/terms")
def list_terms(
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    terms = list(db.scalars(select(TTTerm).order_by(TTTerm.id.desc())))
    return [
        {
            "id": t.id,
            "name": t.name,
            "academic_year": t.academic_year,
            "semester": t.semester,
            "working_days": t.working_days,
        }
        for t in terms
    ]


# ------------------------------------------------------------------ term-scoped workbook import


@router.post("/terms/{term_id}/import/preview")
async def preview_term_workbook(
    term_id: int,
    file: UploadFile = File(...),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    raw = await file.read()
    filename = file.filename or ""
    try:
        validate_upload(raw, filename)
    except UploadLimitError as exc:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    cleanup_expired_previews(db)
    parsed = read_workbook(BytesIO(raw))
    errors = [issue.as_dict() for issue in parsed.errors]
    warnings = [issue.as_dict() for issue in parsed.warnings]
    counts = {
        "errors": len(errors),
        "warnings": len(warnings),
        "sections": len(parsed.data.sections) if parsed.data else 0,
        "courses": len(parsed.data.courses) if parsed.data else 0,
        "teachers": len(parsed.data.teachers) if parsed.data else 0,
        "rooms": len(parsed.data.rooms) if parsed.data else 0,
        "offerings": len(parsed.data.sessions) if parsed.data else 0,
    }
    from datetime import timedelta

    batch = ImportBatch(
        kind="timetable_term_workbook",
        filename=filename,
        uploaded_by=user.id,
        status="preview",
        counts=counts,
        preview_payload={"term_id": term_id, "ok": parsed.ok, "workbook_hex": raw.hex()},
        expires_at=_utcnow() + timedelta(minutes=core_settings.IMPORT_PREVIEW_TTL_MINUTES),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "status": batch.status,
        "ok": parsed.ok,
        "counts": counts,
        "errors": errors,
        "warnings": warnings,
    }


@router.post("/terms/{term_id}/import/{batch_id}/confirm")
def confirm_term_workbook(
    term_id: int,
    batch_id: int,
    allow_delete: bool = Query(default=False),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.kind != "timetable_term_workbook":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
    if batch.status != "preview":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Import batch cannot be confirmed (status: {batch.status}).",
        )
    payload = batch.preview_payload or {}
    if payload.get("term_id") != term_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
    if not payload.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot commit a workbook that has validation errors.",
        )

    raw = bytes.fromhex(payload["workbook_hex"])
    parsed = read_workbook(BytesIO(raw))
    if not parsed.ok or parsed.data is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Workbook is invalid.")

    applied = upsert_import_data_into_term(
        db, term, parsed.data, import_batch_id=batch.id, allow_delete=allow_delete
    )
    batch.status = "committed"
    batch.committed_at = _utcnow()
    batch.counts = {**(batch.counts or {}), **applied}
    batch.preview_payload = None
    log_audit(
        db,
        actor_id=user.id,
        action="import_commit",
        entity_type="timetable_term_workbook",
        entity_id=batch.id,
        details={"term_id": term_id, "filename": batch.filename, "counts": batch.counts},
    )
    db.commit()
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "status": batch.status,
        "counts": batch.counts,
    }


# ------------------------------------------------------------------ background generation jobs


def _run_class_solve_job(
    session_factory: sessionmaker,
    job_id: int,
    term_id: int,
    time_limit_seconds: int,
    seed: int,
    actor_id: int,
    cancel_event: threading.Event,
) -> None:
    try:
        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is None:
                return
            job.status = "running"
            job.started_at = _utcnow()
            db.commit()

            data = load_term_import_data(db, term_id)

        result = solve(
            data,
            SolveOptions(
                time_limit_seconds=time_limit_seconds,
                random_seed=seed,
                cancel_event=cancel_event,
            ),
        )

        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is None:
                return
            if result.cancelled or result.status == "CANCELLED":
                job.status = "cancelled"
                job.diagnostics = list(result.diagnostics)
                job.finished_at = _utcnow()
                db.commit()
                return
            if result.status not in {"OPTIMAL", "FEASIBLE"} or not result.placements:
                job.status = "failed"
                job.diagnostics = list(result.diagnostics)
                job.error_message = result.diagnostics[0] if result.diagnostics else f"Solver returned {result.status}."
                job.finished_at = _utcnow()
                db.commit()
                return

            report = validate(data, result.placements)
            metrics = version_metrics(data, result.placements)
            version, _dropped = save_solver_version(
                db,
                term_id,
                result,
                report,
                seed=seed,
                settings_snapshot=job.settings_snapshot,
                metrics=metrics,
                created_by=actor_id,
            )
            job.status = "done"
            job.version_id = version.id
            job.finished_at = _utcnow()
            db.commit()
    except Exception as exc:  # noqa: BLE001
        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error_message = str(exc)
                job.finished_at = _utcnow()
                db.commit()
    finally:
        with _CANCEL_LOCK:
            _CANCEL_EVENTS.pop(job_id, None)


def _run_exam_solve_job(
    session_factory: sessionmaker,
    job_id: int,
    term_id: int,
    time_limit_seconds: int,
    seed: int,
    actor_id: int,
) -> None:
    try:
        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is None:
                return
            job.status = "running"
            job.started_at = _utcnow()
            db.commit()
            data = load_term_exam_data(db, term_id)

        result = solve_exams(data, time_limit_seconds=time_limit_seconds, random_seed=seed)

        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is None:
                return
            if result.status not in {"OPTIMAL", "FEASIBLE"} or not result.placements:
                job.status = "failed"
                job.diagnostics = list(result.diagnostics)
                job.error_message = result.diagnostics[0] if result.diagnostics else f"Solver returned {result.status}."
                job.finished_at = _utcnow()
                db.commit()
                return
            report = validate_exams(data, result.placements)
            version, _dropped = save_exam_version(
                db,
                term_id,
                result,
                report,
                settings_snapshot=job.settings_snapshot,
                created_by=actor_id,
            )
            job.status = "done"
            job.version_id = version.id
            job.finished_at = _utcnow()
            db.commit()
    except Exception as exc:  # noqa: BLE001
        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error_message = str(exc)
                job.finished_at = _utcnow()
                db.commit()


def _start_generation(
    db: Session,
    term: TTTerm,
    *,
    user: CurrentUser,
    time_limit_seconds: int | None,
    seed: int,
    action: str,
) -> TTGenerationJob:
    limit = int(time_limit_seconds or core_settings.SOLVER_TIME_LIMIT_SECONDS)
    job = TTGenerationJob(
        term_id=term.id,
        schedule_type="class",
        status="queued",
        time_limit_seconds=limit,
        seed=seed,
        settings_snapshot=dict(term.default_settings or {}),
        created_by=user.id,
    )
    db.add(job)
    db.flush()
    log_audit(
        db,
        actor_id=user.id,
        action=action,
        entity_type="timetable_job",
        entity_id=job.id,
        details={"term_id": term.id, "seed": seed, "time_limit_seconds": limit},
    )
    db.commit()
    db.refresh(job)

    cancel_event = threading.Event()
    with _CANCEL_LOCK:
        _CANCEL_EVENTS[job.id] = cancel_event

    factory = sessionmaker(
        bind=db.get_bind(), autocommit=False, autoflush=False, expire_on_commit=False
    )
    worker = threading.Thread(
        target=_run_class_solve_job,
        args=(factory, job.id, term.id, limit, seed, user.id, cancel_event),
        name=f"tt-solve-{job.id}",
        daemon=True,
    )
    worker.start()
    return job


@router.post("/terms/{term_id}/generate", status_code=status.HTTP_202_ACCEPTED)
def start_generation(
    term_id: int,
    payload: GenerateRequest | None = None,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    req = payload or GenerateRequest()
    seed = req.random_seed if req.random_seed is not None else draw_seed()
    job = _start_generation(
        db, term, user=user, time_limit_seconds=req.time_limit_seconds, seed=seed, action="timetable_generate"
    )
    return {"job_id": job.id, "status": job.status, "seed": job.seed}


@router.post("/terms/{term_id}/regenerate", status_code=status.HTTP_202_ACCEPTED)
def start_regeneration(
    term_id: int,
    payload: GenerateRequest | None = None,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    used_seeds = {
        v.seed
        for v in db.scalars(
            select(TTVersion).where(
                TTVersion.term_id == term_id,
                TTVersion.schedule_type == "class",
                TTVersion.seed.is_not(None),
            )
        )
        if v.seed is not None
    }
    fresh_seed = draw_seed(exclude=used_seeds)
    req = payload or GenerateRequest()
    job = _start_generation(
        db,
        term,
        user=user,
        time_limit_seconds=req.time_limit_seconds,
        seed=fresh_seed,
        action="timetable_regenerate",
    )
    return {"job_id": job.id, "status": job.status, "seed": job.seed}


@router.get("/jobs/{job_id}")
def get_job_status(
    job_id: int,
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = db.get(TTGenerationJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return {
        "job_id": job.id,
        "term_id": job.term_id,
        "schedule_type": job.schedule_type,
        "status": job.status,
        "seed": job.seed,
        "version_id": job.version_id,
        "diagnostics": job.diagnostics,
        "error_message": job.error_message,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: int,
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = db.get(TTGenerationJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    with _CANCEL_LOCK:
        ev = _CANCEL_EVENTS.get(job_id)
        if ev is not None:
            ev.set()
    if job.status in {"queued", "running"}:
        job.status = "cancelled"
        job.finished_at = _utcnow()
        db.commit()
    return {"job_id": job.id, "status": job.status}


# ------------------------------------------------------------------ versions, manual adjust, publish, export


@router.get("/terms/{term_id}/versions")
def list_versions(
    term_id: int,
    schedule_type: str = Query(default="class"),
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    versions = list(
        db.scalars(
            select(TTVersion)
            .where(TTVersion.term_id == term_id, TTVersion.schedule_type == schedule_type)
            .order_by(TTVersion.version_number)
        )
    )
    return [
        {
            "id": v.id,
            "term_id": v.term_id,
            "schedule_type": v.schedule_type,
            "version_number": v.version_number,
            "status": v.status,
            "seed": v.seed,
            "solver_status": v.solver_status,
            "objective_value": v.objective_value,
            "manually_edited": v.manually_edited,
            "published_at": v.published_at.isoformat() if v.published_at else None,
        }
        for v in versions
    ]


@router.get("/versions/{version_id}")
def get_version(
    version_id: int,
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    version = db.get(TTVersion, version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found.")
    violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if version.schedule_type == "exam":
        placements = [
            {
                "exam_code": p.exam_code,
                "day": p.day,
                "slot_code": p.slot_code,
                "room_code": p.room_code,
            }
            for p in load_exam_version_placements(db, version.id)
        ]
    else:
        placements = [
            {
                "session_code": p.session_code,
                "occurrence": p.occurrence,
                "day": p.day,
                "start": p.start,
                "end": p.end,
                "room_code": p.room_code,
            }
            for p in load_version_placements(db, version.id)
        ]
    return {
        "id": version.id,
        "term_id": version.term_id,
        "schedule_type": version.schedule_type,
        "version_number": version.version_number,
        "status": version.status,
        "seed": version.seed,
        "solver_status": version.solver_status,
        "objective_value": version.objective_value,
        "manually_edited": version.manually_edited,
        "metrics": version.metrics_json,
        "placements": placements,
        "violations": [{"kind": v.kind, "message": v.message} for v in violations],
    }


@router.post("/versions/{version_id}/move")
def manual_move(
    version_id: int,
    payload: MoveRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    data = load_term_import_data(db, version.term_id)
    current = load_version_placements(db, version.id)
    try:
        adjusted = move_session(
            data,
            current,
            session_code=payload.session_code,
            occurrence=payload.occurrence,
            day=payload.day,
            start_block=payload.start_block,
            room_code=payload.room_code,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not adjusted.ok:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Manual move rejected due to constraint violations; stored timetable unchanged.",
                "violation_kinds": list(adjusted.violation_kinds),
                "violations": [
                    {"kind": v.kind, "message": v.message}
                    for v in adjusted.report.violations
                ],
            },
        )

    replace_version_placements(db, version, adjusted.placements, adjusted.report, manually_edited=True)
    log_audit(
        db,
        actor_id=user.id,
        action="timetable_manual_edit",
        entity_type="timetable_version",
        entity_id=version.id,
        details={
            "op": "move",
            "session_code": payload.session_code,
            "day": payload.day,
            "start_block": payload.start_block,
            "room_code": payload.room_code,
            "violations": 0,
        },
    )
    db.commit()
    return {
        "ok": True,
        "version_id": version.id,
        "violation_kinds": [],
        "violations": [],
    }


@router.post("/versions/{version_id}/swap")
def manual_swap(
    version_id: int,
    payload: SwapRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    data = load_term_import_data(db, version.term_id)
    current = load_version_placements(db, version.id)
    try:
        adjusted = swap_sessions(
            data,
            current,
            first_session_code=payload.first_session_code,
            first_occurrence=payload.first_occurrence,
            second_session_code=payload.second_session_code,
            second_occurrence=payload.second_occurrence,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not adjusted.ok:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Manual swap rejected due to constraint violations; stored timetable unchanged.",
                "violation_kinds": list(adjusted.violation_kinds),
                "violations": [
                    {"kind": v.kind, "message": v.message}
                    for v in adjusted.report.violations
                ],
            },
        )

    replace_version_placements(db, version, adjusted.placements, adjusted.report, manually_edited=True)
    log_audit(
        db,
        actor_id=user.id,
        action="timetable_manual_edit",
        entity_type="timetable_version",
        entity_id=version.id,
        details={
            "op": "swap",
            "first": payload.first_session_code,
            "second": payload.second_session_code,
            "violations": 0,
        },
    )
    db.commit()
    return {
        "ok": True,
        "version_id": version.id,
        "violation_kinds": [],
        "violations": [],
    }


@router.post("/versions/{version_id}/publish")
def publish_version_endpoint(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        version = publish_version(db, version_id, actor_id=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="timetable_publish",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"term_id": version.term_id, "version_number": version.version_number},
    )
    db.commit()
    return {"id": version.id, "status": version.status, "version_number": version.version_number}


@router.post("/versions/{version_id}/unpublish")
def unpublish_version_endpoint(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        version = unpublish_version(db, version_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="timetable_unpublish",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"term_id": version.term_id, "version_number": version.version_number},
    )
    db.commit()
    return {"id": version.id, "status": version.status, "version_number": version.version_number}


@router.get("/versions/{version_id}/export/pdf")
def export_version_pdf(
    version_id: int,
    sections: bool = Query(default=True),
    teachers: bool = Query(default=False),
    rooms: bool = Query(default=False),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> Response:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    stored_violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if stored_violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Export refused: version has {len(stored_violations)} stored violation(s).",
        )
    data = load_term_import_data(db, version.term_id)
    placements = load_version_placements(db, version.id)
    try:
        blob = export_pdf(
            data,
            placements,
            ExportOptions(sections=sections, teachers=teachers, rooms=rooms),
            version=version.version_number,
        )
    except ExportRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="timetable_export",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"format": "pdf", "sections": sections, "teachers": teachers, "rooms": rooms},
    )
    db.commit()
    return Response(
        content=blob,
        media_type=PDF_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="timetable_v{version.version_number}.pdf"'
        },
    )


@router.get("/versions/{version_id}/export/excel")
def export_version_excel(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> Response:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    stored_violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if stored_violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Export refused: version has {len(stored_violations)} stored violation(s).",
        )
    data = load_term_import_data(db, version.term_id)
    placements = load_version_placements(db, version.id)
    try:
        blob = export_excel(data, placements, version=version.version_number)
    except ExportRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="timetable_export",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"format": "excel"},
    )
    db.commit()
    return Response(
        content=blob,
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="timetable_v{version.version_number}.xlsx"'
        },
    )


# ------------------------------------------------------------------ exam schedule endpoints


@router.post("/terms/{term_id}/exams/setup")
def setup_term_exams(
    term_id: int,
    payload: ExamSetupRequest,
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")

    term.default_settings = {**(term.default_settings or {}), "exam_days": list(payload.exam_days)}

    existing_slots = {
        normalize_key(s.code): s
        for s in db.scalars(select(TTExamSlot).where(TTExamSlot.term_id == term_id))
    }
    for idx, slot in enumerate(payload.slots):
        k = normalize_key(slot.code)
        obj = existing_slots.get(k)
        if obj is None:
            obj = TTExamSlot(
                term_id=term_id, code=slot.code, label=slot.label, sort_order=slot.sort_order or idx
            )
            db.add(obj)
            existing_slots[k] = obj
        else:
            obj.label = slot.label
            obj.sort_order = slot.sort_order or idx

    existing_invigs = {
        normalize_key(i.name): i
        for i in db.scalars(select(TTExamInvigilator).where(TTExamInvigilator.term_id == term_id))
    }
    for inv in payload.invigilators:
        k = normalize_key(inv.name)
        obj = existing_invigs.get(k)
        if obj is None:
            obj = TTExamInvigilator(
                term_id=term_id, name=inv.name, available_days=list(inv.available_days)
            )
            db.add(obj)
            existing_invigs[k] = obj
        else:
            obj.available_days = list(inv.available_days)
    db.flush()

    sections_by_code = {
        normalize_key(s.code): s
        for s in db.scalars(select(TTSection).where(TTSection.term_id == term_id))
    }
    existing_exams = {
        normalize_key(e.code): e
        for e in db.scalars(select(TTExam).where(TTExam.term_id == term_id))
    }
    for item in payload.exams:
        sec_objs = []
        for sc in item.section_codes:
            sec = sections_by_code.get(normalize_key(sc))
            if sec is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown section '{sc}'."
                )
            sec_objs.append(sec)
        inv_objs = []
        for iname in item.invigilators:
            inv = existing_invigs.get(normalize_key(iname))
            if inv is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown invigilator '{iname}'."
                )
            inv_objs.append(inv)
        k = normalize_key(item.code)
        obj = existing_exams.get(k)
        if obj is None:
            obj = TTExam(
                term_id=term_id,
                code=item.code,
                course_code=item.course_code,
                course_name=item.course_name,
                common_group=item.common_group,
                min_capacity=item.min_capacity,
            )
            obj.sections = sec_objs
            obj.invigilators = inv_objs
            db.add(obj)
        else:
            obj.course_code = item.course_code
            obj.course_name = item.course_name
            obj.common_group = item.common_group
            obj.min_capacity = item.min_capacity
            obj.sections = sec_objs
            obj.invigilators = inv_objs

    db.commit()
    return {"term_id": term_id, "exams": len(payload.exams), "slots": len(payload.slots)}


@router.post("/terms/{term_id}/exams/generate", status_code=status.HTTP_202_ACCEPTED)
def start_exam_generation(
    term_id: int,
    payload: GenerateRequest | None = None,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    req = payload or GenerateRequest()
    limit = int(req.time_limit_seconds or 60)
    seed = req.random_seed if req.random_seed is not None else draw_seed()

    job = TTGenerationJob(
        term_id=term_id,
        schedule_type="exam",
        status="queued",
        time_limit_seconds=limit,
        seed=seed,
        settings_snapshot=dict(term.default_settings or {}),
        created_by=user.id,
    )
    db.add(job)
    db.flush()
    log_audit(
        db,
        actor_id=user.id,
        action="exam_generate",
        entity_type="timetable_job",
        entity_id=job.id,
        details={"term_id": term_id, "seed": seed},
    )
    db.commit()
    db.refresh(job)

    factory = sessionmaker(
        bind=db.get_bind(), autocommit=False, autoflush=False, expire_on_commit=False
    )
    worker = threading.Thread(
        target=_run_exam_solve_job,
        args=(factory, job.id, term_id, limit, seed, user.id),
        name=f"tt-exam-solve-{job.id}",
        daemon=True,
    )
    worker.start()
    return {"job_id": job.id, "status": job.status, "seed": job.seed}


@router.get("/versions/{version_id}/export/exam-pdf")
def export_exam_version_pdf(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> Response:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "exam":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam version not found.")
    stored_violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if stored_violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Export refused: exam version has {len(stored_violations)} stored violation(s).",
        )
    data = load_term_exam_data(db, version.term_id)
    placements = load_exam_version_placements(db, version.id)
    try:
        blob = export_exam_pdf(data, placements, version=version.version_number)
    except ExportRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="exam_export",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"format": "pdf"},
    )
    db.commit()
    return Response(
        content=blob,
        media_type=PDF_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="exam_schedule_v{version.version_number}.pdf"'
        },
    )


@router.get("/versions/{version_id}/export/exam-excel")
def export_exam_version_excel(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> Response:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "exam":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam version not found.")
    stored_violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if stored_violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Export refused: exam version has {len(stored_violations)} stored violation(s).",
        )
    data = load_term_exam_data(db, version.term_id)
    placements = load_exam_version_placements(db, version.id)
    try:
        blob = export_exam_excel(data, placements, version=version.version_number)
    except ExportRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="exam_export",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"format": "excel"},
    )
    db.commit()
    return Response(
        content=blob,
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="exam_schedule_v{version.version_number}.xlsx"'
        },
    )

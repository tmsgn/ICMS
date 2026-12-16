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
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import AuditLog, log_audit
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

from .display import (
    enrich_class_placement,
    format_move_success,
    format_swap_success,
    format_violation,
    rule_label,
)
from .engine.adjust import move_session, swap_sessions
from .engine.exam import solve_exams, validate_exams
from .engine.keys import normalize_key
from .engine.rules import day_name
from .engine.seeding import draw_seed
from .engine.solver import SolveOptions, solve
from .engine.validator import validate
from .engine.versions import version_metrics
from .exam_export import export_exam_excel, export_exam_pdf
from .export import (
    ExportOptions,
    ExportRefused,
    _course_name,
    _room_display,
    _section_display_name,
    _short_type,
    export_excel,
    export_pdf,
    room_cell_lines,
    section_cell_lines,
    teacher_cell_lines,
)
from .importer import read_workbook
from .importers import upsert_import_data_into_term
from .layout import block_label, build_day_grid, room_display, section_display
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


def _batch_term_id(db: Session, batch: ImportBatch) -> int | None:
    """Resolve the term_id associated with a term-scoped workbook ImportBatch."""
    payload = batch.preview_payload or {}
    if isinstance(payload.get("term_id"), int):
        return int(payload["term_id"])
    counts = batch.counts or {}
    if isinstance(counts.get("term_id"), int):
        return int(counts["term_id"])
    audit_row = db.scalar(
        select(AuditLog)
        .where(
            AuditLog.entity_type == "timetable_term_workbook",
            AuditLog.entity_id == batch.id,
        )
        .order_by(AuditLog.id.desc())
    )
    if audit_row is not None and isinstance((audit_row.details or {}).get("term_id"), int):
        return int(audit_row.details["term_id"])
    return None


def _public_batch_counts(counts: dict[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (counts or {}).items() if k != "term_id"}


def _summary_metrics(metrics_json: dict[str, Any] | None) -> dict[str, Any]:
    """Return scalar summary metrics (omitting bulky per-section room lists)."""
    return {
        k: v
        for k, v in (metrics_json or {}).items()
        if not isinstance(v, (list, dict))
    }


@router.get("/terms/{term_id}/import/batches")
def list_term_import_batches(
    term_id: int,
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List per-term workbook import batches (preview, committed, cancelled, expired)."""
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    cleanup_expired_previews(db)
    batches = list(
        db.scalars(
            select(ImportBatch)
            .where(ImportBatch.kind == "timetable_term_workbook")
            .order_by(ImportBatch.id.desc())
        )
    )
    out: list[dict[str, Any]] = []
    for batch in batches:
        if _batch_term_id(db, batch) != term_id:
            continue
        out.append(
            {
                "batch_id": batch.id,
                "term_id": term_id,
                "kind": batch.kind,
                "filename": batch.filename,
                "uploaded_by": batch.uploaded_by,
                "status": batch.status,
                "counts": _public_batch_counts(batch.counts),
                "created_at": batch.created_at.isoformat() if batch.created_at else None,
                "committed_at": batch.committed_at.isoformat() if batch.committed_at else None,
            }
        )
    return out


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
        counts={**counts, "term_id": term_id},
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
    if _batch_term_id(db, batch) != term_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
    cleanup_expired_previews(db)
    db.refresh(batch)
    if batch.status != "preview":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Import batch cannot be confirmed (status: {batch.status}).",
        )
    payload = batch.preview_payload or {}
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
    merged_counts = {**_public_batch_counts(batch.counts), **applied}
    batch.status = "committed"
    batch.committed_at = _utcnow()
    batch.counts = {**merged_counts, "term_id": term_id}
    batch.preview_payload = None
    log_audit(
        db,
        actor_id=user.id,
        action="import_commit",
        entity_type="timetable_term_workbook",
        entity_id=batch.id,
        details={"term_id": term_id, "filename": batch.filename, "counts": merged_counts},
    )
    db.commit()
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "status": batch.status,
        "counts": merged_counts,
    }


@router.post("/terms/{term_id}/import/{batch_id}/cancel")
def cancel_term_workbook(
    term_id: int,
    batch_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cancel a pending term-scoped workbook import preview server-side."""
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.kind != "timetable_term_workbook":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
    if _batch_term_id(db, batch) != term_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
    cleanup_expired_previews(db)
    db.refresh(batch)
    if batch.status != "preview":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Import batch cannot be cancelled (status: {batch.status}).",
        )
    batch.status = "cancelled"
    batch.preview_payload = None
    log_audit(
        db,
        actor_id=user.id,
        action="import_cancel",
        entity_type="timetable_term_workbook",
        entity_id=batch.id,
        details={"term_id": term_id, "filename": batch.filename},
    )
    db.commit()
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "status": batch.status,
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
    version_ids = [v.id for v in versions]
    violation_counts: dict[int, int] = {}
    if version_ids:
        rows = db.execute(
            select(TTViolation.version_id, func.count(TTViolation.id))
            .where(TTViolation.version_id.in_(version_ids))
            .group_by(TTViolation.version_id)
        ).all()
        violation_counts = {int(vid): int(cnt) for vid, cnt in rows}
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
            "violations_count": violation_counts.get(v.id, 0),
            "metrics": _summary_metrics(v.metrics_json),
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
        data = None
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
        data = load_term_import_data(db, version.term_id)
        placements = [
            enrich_class_placement(p, data)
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
        "violations": [format_violation(v.kind, v.message, data) for v in violations],
    }


@router.get("/versions/{version_id}/resources")
def get_version_resources(
    version_id: int,
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List available section, teacher, and room keys for officer grid dropdowns."""
    version = db.get(TTVersion, version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found.")
    data = load_term_import_data(db, version.term_id)

    sections = sorted(
        (
            {
                "key": sec.code,
                "code": sec.code,
                "display_name": section_display(sec),
                "department": sec.department,
                "program": sec.program,
                "year": sec.year,
            }
            for sec in data.sections.values()
        ),
        key=lambda item: (item["display_name"].casefold(), item["code"].casefold()),
    )
    teachers = sorted(
        (
            {
                "key": t.name,
                "name": t.name,
                "title": t.title,
            }
            for t in data.teachers.values()
        ),
        key=lambda item: item["name"].casefold(),
    )
    rooms = sorted(
        (
            {
                "key": r.code,
                "code": r.code,
                "display_name": room_display(r, r.code),
                "building": r.building,
                "room_type": r.room_type,
                "capacity": r.capacity,
            }
            for r in data.rooms.values()
        ),
        key=lambda item: item["code"].casefold(),
    )
    return {
        "version_id": version.id,
        "term_id": version.term_id,
        "sections": sections,
        "teachers": teachers,
        "rooms": rooms,
    }


@router.get("/versions/{version_id}/grid")
def get_version_grid(
    version_id: int,
    kind: str = Query(default="section"),
    key: str = Query(default=""),
    _user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return an officer BDU grid (same days/rows model as public grid) plus structured cells."""
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")

    norm_kind = kind.strip().casefold()
    if norm_kind not in {"section", "teacher", "room"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query parameter 'kind' must be one of: section, teacher, room.",
        )
    if not key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query parameter 'key' is required.",
        )

    term = db.get(TTTerm, version.term_id)
    data = load_term_import_data(db, version.term_id)
    placements = load_version_placements(db, version.id)
    norm_key = normalize_key(key)

    if norm_kind == "section":
        sec = data.sections.get(norm_key)
        if sec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")
        resolved_code = sec.code
        label = section_display(sec)
        lines_fn = lambda d, s, p: section_cell_lines(d, s, p, sec)
    elif norm_kind == "teacher":
        teacher = data.teachers.get(norm_key)
        if teacher is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Teacher not found.")
        resolved_code = teacher.name
        label = f"{teacher.title} {teacher.name}".strip() if teacher.title else teacher.name
        lines_fn = teacher_cell_lines
    else:
        room = data.rooms.get(norm_key)
        if room is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found.")
        resolved_code = room.code
        label = room_display(room, room.code)
        lines_fn = room_cell_lines

    grid = build_day_grid(
        data,
        resolved_code,
        placements,
        kind=norm_kind,
        header_section=label,
        lines_fn=lines_fn,
        allow_invalid=True,
    )

    sessions_by_key = {normalize_key(s.code): s for s in data.sessions}
    blocks_by_start = {
        b.start: b for b in data.time_blocks if b.kind == "teaching"
    }
    blocks_by_end = {
        b.end: b for b in data.time_blocks if b.kind == "teaching"
    }

    days = list(grid.columns)
    n_cols = 1 + len(days)
    cells_by_pos: dict[tuple[int, int], dict[str, Any]] = {}
    covered: set[tuple[int, int]] = set()
    flat_cells: list[dict[str, Any]] = []

    for cell in grid.cells:
        row = cell.start_block
        col = 1 + cell.col
        for r in range(row, row + cell.rowspan):
            for c in range(col, col + cell.colspan):
                covered.add((r, c))

        lines: list[str] = []
        cell_entries: list[dict[str, Any]] = []
        for idx, entry in enumerate(cell.entries):
            if idx:
                lines.append("")
            lines.extend(entry.lines)
            session = sessions_by_key.get(normalize_key(entry.session_code))
            start_blk = blocks_by_start.get(entry.start_minutes)
            end_blk = blocks_by_end.get(entry.end_minutes)
            entry_dict = {
                "session_code": entry.session_code,
                "occurrence": entry.occurrence,
                "day": cell.day,
                "day_name": day_name(cell.day),
                "start": entry.start_minutes,
                "end": entry.end_minutes,
                "start_block": start_blk.code if start_blk else None,
                "end_block": end_blk.code if end_blk else None,
                "start_label": block_label(data, start_blk) if start_blk else "",
                "end_label": block_label(data, end_blk) if end_blk else "",
                "rowspan": cell.rowspan,
                "course_code": session.course_code if session else "",
                "course_name": _course_name(data, session) if session else entry.session_code,
                "session_type": _short_type(session) if session else "",
                "group": entry.group if (session and session.scope == "group") else None,
                "teachers": list(session.teachers) if session else [],
                "sections": [
                    _section_display_name(data, sc) for sc in (session.section_codes if session else ())
                ],
                "section_codes": list(session.section_codes) if session else [],
                "room": entry.placement.room_code,
                "room_display": _room_display(data, entry.placement.room_code),
                "lines": list(entry.lines),
                "manually_edited": bool(version.manually_edited),
            }
            cell_entries.append(entry_dict)
            flat_cells.append(entry_dict)

        cells_by_pos[(row, col)] = {
            "type": "session",
            "rowspan": cell.rowspan,
            "colspan": cell.colspan,
            "lines": lines,
            "entries": cell_entries,
        }

    rows: list[list[dict[str, Any]]] = []
    for row_idx, block in enumerate(data.time_blocks):
        t_label = block_label(data, block)
        if block.kind == "lunch":
            rows.append([{"type": "lunch", "colspan": n_cols, "label": "Lunch break", "time": t_label}])
            continue
        row_cells: list[dict[str, Any]] = [{"type": "time", "code": block.code, "label": t_label}]
        for col in range(1, n_cols):
            if (row_idx, col) in cells_by_pos:
                row_cells.append(cells_by_pos[(row_idx, col)])
            elif (row_idx, col) not in covered:
                row_cells.append({"type": "empty"})
        rows.append(row_cells)

    flat_cells.sort(key=lambda c: (c["day"], c["start"], c["session_code"], c["occurrence"]))

    return {
        "version_id": version.id,
        "term_id": version.term_id,
        "term_name": term.name if term else "",
        "version_number": version.version_number,
        "status": version.status,
        "manually_edited": bool(version.manually_edited),
        "kind": norm_kind,
        "key": resolved_code,
        "label": label,
        "days": days,
        "rows": rows,
        "cells": flat_cells,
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
                "rule_labels": [rule_label(k) for k in adjusted.violation_kinds],
                "violations": [
                    format_violation(v.kind, v.message, data)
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
        "display_message": format_move_success(
            data,
            payload.session_code,
            payload.day,
            payload.start_block,
            payload.room_code,
        ),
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
                "rule_labels": [rule_label(k) for k in adjusted.violation_kinds],
                "violations": [
                    format_violation(v.kind, v.message, data)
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
        "display_message": format_swap_success(
            data,
            payload.first_session_code,
            payload.second_session_code,
        ),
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

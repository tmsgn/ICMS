"""Officer FastAPI routes for the timetable module (T5).

Every route requires ``timetable_officer`` or ``admin``.
Generation runs in a background thread (never inside the request) with
database-persisted job status (queued -> running -> done | failed | cancelled).
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import AuditLog, log_audit
from app.core.config import settings as core_settings
from app.core.db import get_db
from app.core.faculties import (
    Faculty,
    get_or_create_default_faculty,
    normalize_faculty_code,
)
from app.core.imports import (
    ImportBatch,
    PreviewExpiredError,
    UploadLimitError,
    cleanup_expired_previews,
    validate_upload,
)
from app.core.roles import ROLE_ADMIN, ROLE_TIMETABLE_OFFICER, require_roles
from app.core.security import CurrentUser

from .campus import (
    canonical_room_code,
    compute_preview_lecturer_match_candidates,
    get_or_create_campus_lecturer_exact,
    get_or_create_campus_room,
)
from .display import (
    enrich_class_placement,
    format_exam_move_success,
    format_exam_swap_success,
    format_lab_pair_move_success,
    format_move_success,
    format_swap_success,
    format_time_range,
    format_violation,
    rule_label,
)
from .engine.adjust import find_pair_partner_index, move_lab_pair, move_session, swap_sessions
from .engine.ethiopian import (
    ethiopian_weekday,
    format_ethiopian_clock,
    format_ethiopian_date,
    parse_ethiopian_clock,
    parse_ethiopian_date,
    parse_western_clock,
    try_parse_ethiopian_date,
)
from .engine.exam import (
    DEFAULT_BDU_YEAR_USUAL_SLOTS,
    EXCEPTION_ONLY_START_MINUTE,
    analyze_exam_schedule,
    effective_exam_days,
    find_cross_year_common_groups,
    is_early_exam_date,
    move_exam,
    normalize_exam_kind,
    normalize_program_year_usual_slots,
    normalize_year_usual_slots,
    program_year_usual_slots_dict,
    same_exam_day,
    solve_exams,
    swap_exams,
    validate_exams,
    year_usual_slots_dict,
)
from .engine.feasibility import compute_feasible_moves, resolve_pair_window
from .engine.keys import normalize_key
from .engine.models import Placement
from .engine.rules import day_name, paired_lab_keys
from .engine.seeding import draw_seed
from .engine.solver import SolveOptions, solve
from .engine.validator import validate
from .engine.versions import version_metrics
from .exam_export import export_exam_excel, export_exam_pdf
from .exam_importer import (
    ParsedExamWorkbook,
    analyze_bdu_flat_exam_sheet,
    derive_exams_from_offerings,
    exam_template_bytes,
    looks_like_bdu_flat_exam_sheet,
    read_exam_workbook,
    upsert_exam_workbook_into_term,
)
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
from .importers import compute_workbook_settings_changes, upsert_import_data_into_term
from .layout import (
    block_label,
    build_day_grid,
    build_room_display_map,
    duplicate_room_display_names,
    format_room_display,
    room_display,
    section_display,
)
from .models import (
    TTCampusLecturer,
    TTExam,
    TTExamInvigilator,
    TTExamPlacement,
    TTExamSlot,
    TTGenerationJob,
    TTPlacedSession,
    TTRoom,
    TTSection,
    TTTerm,
    TTVersion,
    TTViolation,
)
from .repository import (
    CrossFacultyConflictError,
    bump_version_revision,
    get_exam_kind_config,
    get_next_redo_row,
    get_next_undo_row,
    load_exam_version_data,
    load_exam_version_placements,
    load_term_exam_data,
    load_term_import_data,
    load_version_placements,
    mark_edit_redone,
    mark_edit_undone,
    publish_version,
    record_manual_edit_row,
    replace_version_placements,
    save_exam_version,
    save_imported_exam_draft_version,
    save_solver_version,
    serialize_exam_import_data,
    serialize_version_history,
    unpublish_version,
    update_exam_kind_config,
    version_last_modified_token,
)
from .template import template_bytes

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MIME = "application/pdf"

router = APIRouter(prefix="/timetable", tags=["timetable"])
_officer = require_roles(ROLE_TIMETABLE_OFFICER, ROLE_ADMIN)
_admin_only = require_roles(ROLE_ADMIN)


def _assert_term_access(user: CurrentUser, term: TTTerm) -> None:
    """Fail-closed faculty scoping check for every officer timetable route."""
    if user.role == ROLE_ADMIN:
        return
    if user.role == ROLE_TIMETABLE_OFFICER:
        if user.faculty_id is None or term.faculty_id != user.faculty_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access another faculty's timetable data.",
            )
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Insufficient permissions for timetable data.",
    )


def _get_term_for_user(db: Session, term_id: int, user: CurrentUser) -> TTTerm:
    term = db.get(TTTerm, term_id)
    if term is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Term not found.")
    _assert_term_access(user, term)
    return term


def _get_faculty_name(db: Session, term_id: int) -> str | None:
    term = db.get(TTTerm, term_id)
    if term is None or term.faculty_id is None:
        return None
    faculty = db.get(Faculty, term.faculty_id)
    return faculty.name if faculty is not None else None


def _serialize_faculty(faculty: Faculty) -> dict[str, Any]:
    return {
        "id": faculty.id,
        "code": faculty.code,
        "name": faculty.name,
        "short_name": faculty.short_name,
        "is_active": faculty.is_active,
    }

# Active cancel events keyed by job_id (in-process signaling for running worker threads)
_CANCEL_EVENTS: dict[int, threading.Event] = {}
_CANCEL_LOCK = threading.Lock()

# Bounded LRU cache for (db_bind_key, version_id, last_modified) -> (ImportData, placements).
_VERSION_PROBLEM_CACHE_MAX = 16
_VERSION_PROBLEM_CACHE: OrderedDict[tuple[str, int, str], tuple[Any, Any]] = OrderedDict()
_CACHE_LOCK = threading.Lock()


def _bind_cache_prefix(db: Session) -> str:
    bind = db.get_bind()
    return f"{id(bind)}:{bind.url}"


def _invalidate_bind_cache(db: Session) -> None:
    prefix = _bind_cache_prefix(db)
    with _CACHE_LOCK:
        stale = [k for k in _VERSION_PROBLEM_CACHE if k[0] == prefix]
        for k in stale:
            _VERSION_PROBLEM_CACHE.pop(k, None)


def _get_cached_version_problem(
    db: Session, version: TTVersion, last_modified: str
) -> tuple[Any, Any, bool]:
    key = (_bind_cache_prefix(db), version.id, last_modified)
    with _CACHE_LOCK:
        cached = _VERSION_PROBLEM_CACHE.get(key)
        if cached is not None:
            _VERSION_PROBLEM_CACHE.move_to_end(key)
            return cached[0], cached[1], True
    data = load_term_import_data(db, version.term_id)
    placements = load_version_placements(db, version.id)
    with _CACHE_LOCK:
        _VERSION_PROBLEM_CACHE[key] = (data, placements)
        _VERSION_PROBLEM_CACHE.move_to_end(key)
        while len(_VERSION_PROBLEM_CACHE) > _VERSION_PROBLEM_CACHE_MAX:
            _VERSION_PROBLEM_CACHE.popitem(last=False)
    return data, placements, False


DEFAULT_TERM_SETTINGS: dict[str, Any] = {
    "solver_time_limit_seconds": 120,
    "w_gap": 10,
    "w_day_length": 1,
    "w_home_room": 120,
    "w_extra_room": 80,
    "w_room_switch": 60,
    "w_afternoon": 20,
    "w_start": 8,
    "band_mode": False,
    "allow_single_period_in_band_mode": True,
    "allow_cross_band_sessions": False,
    "one_lab_per_half_day": True,
    "random_seed": None,
    # Exam scheduling settings
    "exam_duration_minutes": 90,
    "w_exam_room_stability": 100,
    "min_rest_days": 0,
    "min_rest_days_hard": False,
    "seating_ratio": 1.0,
    "use_ethiopian_clock": True,
    "year_usual_slots": {"2": "8:00", "3+": "2:30"},
    "program_year_usual_slots": {},
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


# ------------------------------------------------------------------ schemas


class CreateFacultyRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=150)
    short_name: str | None = Field(default=None, max_length=64)


class CreateTermRequest(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    academic_year: str = ""
    semester: str = ""
    working_days: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    default_settings: dict[str, Any] = Field(default_factory=dict)
    faculty_id: int | None = None


class GenerateRequest(BaseModel):
    time_limit_seconds: int | None = None
    random_seed: int | None = None
    exam_kind: Literal["mid", "final"] | None = None


class LecturerResolutionItem(BaseModel):
    action: Literal["link", "create_new"]
    campus_lecturer_id: int | None = None


class ConfirmImportRequest(BaseModel):
    allow_delete: bool = False
    lecturer_resolutions: dict[str, LecturerResolutionItem] | None = None


def _validate_working_days(days: list[int]) -> list[int]:
    if not days:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="working_days must include at least one day (1=Monday .. 6=Saturday).",
        )
    cleaned: list[int] = []
    for d in days:
        di = int(d)
        if not (1 <= di <= 6):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid working day {d}; allowed values are 1 (Monday) through 6 (Saturday).",
            )
        if di not in cleaned:
            cleaned.append(di)
    return sorted(cleaned)


class TermSettingsPayload(BaseModel):
    working_days: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    solver_time_limit_seconds: int = Field(default=120, ge=5, le=600)
    w_gap: int = Field(default=10, ge=0, le=1000)
    w_day_length: int = Field(default=1, ge=0, le=1000)
    w_home_room: int = Field(default=120, ge=0, le=1000)
    w_extra_room: int = Field(default=80, ge=0, le=1000)
    w_room_switch: int = Field(default=60, ge=0, le=1000)
    w_afternoon: int = Field(default=20, ge=0, le=1000)
    w_start: int = Field(default=8, ge=0, le=1000)
    band_mode: bool = False
    allow_single_period_in_band_mode: bool = True
    allow_cross_band_sessions: bool = False
    one_lab_per_half_day: bool = True
    random_seed: int | None = Field(default=None, ge=0, le=2_147_483_646)
    exam_duration_minutes: int = Field(default=90, ge=30, le=360)
    w_exam_room_stability: int = Field(default=100, ge=0, le=1000)
    min_rest_days: int = Field(default=0, ge=0, le=7)
    min_rest_days_hard: bool = False
    seating_ratio: float = Field(default=1.0, ge=0.25, le=2.0)
    use_ethiopian_clock: bool = True
    year_usual_slots: dict[str, str] = Field(
        default_factory=lambda: {"2": "8:00", "3+": "2:30"}
    )
    program_year_usual_slots: dict[str, str] = Field(default_factory=dict)


class TermSettingsUpdateRequest(BaseModel):
    working_days: list[int] | None = None
    solver_time_limit_seconds: int | None = Field(default=None, ge=5, le=600)
    w_gap: int | None = Field(default=None, ge=0, le=1000)
    w_day_length: int | None = Field(default=None, ge=0, le=1000)
    w_home_room: int | None = Field(default=None, ge=0, le=1000)
    w_extra_room: int | None = Field(default=None, ge=0, le=1000)
    w_room_switch: int | None = Field(default=None, ge=0, le=1000)
    w_afternoon: int | None = Field(default=None, ge=0, le=1000)
    w_start: int | None = Field(default=None, ge=0, le=1000)
    band_mode: bool | None = None
    allow_single_period_in_band_mode: bool | None = None
    allow_cross_band_sessions: bool | None = None
    one_lab_per_half_day: bool | None = None
    random_seed: int | None = Field(default=None, ge=0, le=2_147_483_646)
    exam_duration_minutes: int | None = Field(default=None, ge=30, le=360)
    w_exam_room_stability: int | None = Field(default=None, ge=0, le=1000)
    min_rest_days: int | None = Field(default=None, ge=0, le=7)
    min_rest_days_hard: bool | None = None
    seating_ratio: float | None = Field(default=None, ge=0.25, le=2.0)
    use_ethiopian_clock: bool | None = None
    year_usual_slots: dict[str, str] | None = None
    program_year_usual_slots: dict[str, str] | None = None


class TermSettingsResponse(BaseModel):
    term_id: int
    settings: TermSettingsPayload
    defaults: TermSettingsPayload


class MoveRequest(BaseModel):
    session_code: str
    occurrence: int = 0
    day: int
    start_block: str
    room_code: str
    move_pair: bool = True
    partner_start_block: str | None = None
    expected_last_modified: str | None = None


class SwapRequest(BaseModel):
    first_session_code: str
    first_occurrence: int = 0
    second_session_code: str
    second_occurrence: int = 0
    expected_last_modified: str | None = None


class UndoRedoRequest(BaseModel):
    expected_last_modified: str | None = None


class ExamSlotIn(BaseModel):
    code: str
    label: str
    sort_order: int | None = None
    start_time: str | None = None
    start_minute: int | None = Field(default=None, ge=0, le=1439)
    duration_minutes: int | None = Field(default=None, ge=15, le=480)
    is_exception_only: bool | None = None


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
    min_capacity: int = Field(default=0, ge=0)
    allowed_slots: list[str] = Field(default_factory=list)
    fixed_day: str | None = None
    fixed_slot_code: str | None = None
    rest_day_exception: bool = False
    rest_day_exception_reason: str = ""


class ExamSetupRequest(BaseModel):
    exam_kind: Literal["mid", "final"] | None = None
    exam_days: list[str] = Field(default_factory=lambda: ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"])
    exam_duration_minutes: int | None = Field(default=None, ge=30, le=360)
    min_rest_days: int | None = Field(default=None, ge=0, le=7)
    min_rest_days_hard: bool | None = None
    year_usual_slots: dict[str, str] | None = None
    program_year_usual_slots: dict[str, str] | None = None
    slots: list[ExamSlotIn]
    invigilators: list[ExamInvigilatorIn] = Field(default_factory=list)
    exams: list[ExamItemIn]


class CommonGroupTimeRequest(BaseModel):
    common_group: str = Field(min_length=1, max_length=64)
    slot_code: str = Field(min_length=1, max_length=64)
    exam_kind: Literal["mid", "final"] | None = None


class FromOfferingsConfirmRequest(BaseModel):
    exam_kind: Literal["mid", "final"] | None = None
    excluded_codes: list[str] = Field(default_factory=list)
    common_group_overrides: dict[str, str] = Field(default_factory=dict)
    allowed_slots_overrides: dict[str, list[str]] = Field(default_factory=dict)
    fixed_day_overrides: dict[str, str | None] = Field(default_factory=dict)
    fixed_slot_overrides: dict[str, str | None] = Field(default_factory=dict)
    common_group_slot_choices: dict[str, str] = Field(default_factory=dict)


class ExamMoveRequest(BaseModel):
    exam_code: str
    target_day: str
    target_slot_code: str
    target_room_code: str
    move_common_group: bool = False
    allow_rest_day_exception: bool = False
    allow_time_exception: bool = False
    exception_reason: str = ""


class ExamSwapRequest(BaseModel):
    exam_code_a: str
    exam_code_b: str
    allow_rest_day_exception: bool = False
    allow_time_exception: bool = False
    exception_reason: str = ""


class TermRoomUpsertRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    building: str = ""
    capacity: int = Field(ge=1)
    room_type: str = "lecture_hall"
    room_types: list[str] | None = None
    display_name: str = ""


# ------------------------------------------------------------------ template & terms


@router.get("/template")
def download_template(_user: CurrentUser = Depends(_officer)) -> Response:
    return Response(
        content=template_bytes(),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": 'attachment; filename="timetable_template.xlsx"'},
    )


@router.get("/faculties")
def list_faculties(
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List active faculties (all for admin; own faculty only for timetable_officer)."""
    if user.role == ROLE_ADMIN:
        faculties = list(
            db.scalars(
                select(Faculty)
                .where(Faculty.is_active.is_(True))
                .order_by(Faculty.name)
            )
        )
        return [_serialize_faculty(f) for f in faculties]
    if user.faculty_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is not assigned to a faculty.",
        )
    faculty = db.get(Faculty, user.faculty_id)
    if faculty is None or not faculty.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your assigned faculty is inactive or missing.",
        )
    return [_serialize_faculty(faculty)]


@router.post("/faculties", status_code=status.HTTP_201_CREATED)
def create_faculty(
    payload: CreateFacultyRequest,
    user: CurrentUser = Depends(_admin_only),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a new faculty (admin only)."""
    code = normalize_faculty_code(payload.code)
    name = payload.name.strip()
    if not code:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Faculty code cannot be blank.",
        )
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Faculty name cannot be blank.",
        )
    existing = db.scalar(select(Faculty).where(Faculty.code == code))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Faculty code '{code}' already exists.",
        )
    short_name = (payload.short_name or "").strip() or name
    faculty = Faculty(
        code=code,
        name=name,
        short_name=short_name,
        is_active=True,
    )
    db.add(faculty)
    db.flush()
    log_audit(
        db,
        actor_id=user.id,
        action="faculty_create",
        entity_type="faculty",
        entity_id=faculty.id,
        details={"code": faculty.code, "name": faculty.name, "short_name": faculty.short_name},
    )
    db.commit()
    db.refresh(faculty)
    return _serialize_faculty(faculty)


@router.post("/terms", status_code=status.HTTP_201_CREATED)
def create_term(
    payload: CreateTermRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if user.role == ROLE_ADMIN:
        if payload.faculty_id is not None:
            faculty = db.get(Faculty, payload.faculty_id)
            if faculty is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Faculty not found."
                )
            if not faculty.is_active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot create a term for an inactive faculty.",
                )
        else:
            faculty = get_or_create_default_faculty(db)
    else:
        if user.faculty_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account is not assigned to a faculty.",
            )
        if payload.faculty_id is not None and payload.faculty_id != user.faculty_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to create a term for another faculty.",
            )
        faculty = db.get(Faculty, user.faculty_id)
        if faculty is None or not faculty.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your assigned faculty is inactive or missing.",
            )

    clean_name = payload.name.strip()
    existing = db.scalar(
        select(TTTerm).where(
            TTTerm.faculty_id == faculty.id,
            TTTerm.name == clean_name,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Term '{payload.name}' already exists for {faculty.name}.",
        )
    validated_days = _validate_working_days(list(payload.working_days))
    term = TTTerm(
        faculty_id=faculty.id,
        name=clean_name,
        academic_year=payload.academic_year.strip(),
        semester=payload.semester.strip(),
        working_days=validated_days,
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
        "faculty_id": faculty.id,
        "faculty_code": faculty.code,
        "faculty_name": faculty.name,
    }


@router.get("/terms")
def list_terms(
    faculty_id: int | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(TTTerm).order_by(TTTerm.id.desc())
    if user.role == ROLE_ADMIN:
        if faculty_id is not None:
            stmt = stmt.where(TTTerm.faculty_id == faculty_id)
    else:
        if user.faculty_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account is not assigned to a faculty.",
            )
        if faculty_id is not None and faculty_id != user.faculty_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to view another faculty's terms.",
            )
        stmt = stmt.where(TTTerm.faculty_id == user.faculty_id)
    terms = list(db.scalars(stmt))
    fac_ids = {t.faculty_id for t in terms}
    fac_map = (
        {f.id: f for f in db.scalars(select(Faculty).where(Faculty.id.in_(fac_ids)))}
        if fac_ids
        else {}
    )
    return [
        {
            "id": t.id,
            "name": t.name,
            "academic_year": t.academic_year,
            "semester": t.semester,
            "working_days": t.working_days,
            "faculty_id": t.faculty_id,
            "faculty_code": fac_map[t.faculty_id].code if t.faculty_id in fac_map else None,
            "faculty_name": fac_map[t.faculty_id].name if t.faculty_id in fac_map else None,
        }
        for t in terms
    ]


def _resolve_term_settings(term: TTTerm) -> TermSettingsPayload:
    raw = term.default_settings or {}
    merged: dict[str, Any] = {
        "working_days": list(raw.get("working_days") or term.working_days or [1, 2, 3, 4, 5])
    }
    for key, default_val in DEFAULT_TERM_SETTINGS.items():
        if key in raw and raw[key] is not None:
            merged[key] = raw[key]
        else:
            merged[key] = default_val
    return TermSettingsPayload(**merged)


@router.get("/terms/{term_id}/settings", response_model=TermSettingsResponse)
def get_term_settings(
    term_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> TermSettingsResponse:
    term = _get_term_for_user(db, term_id, user)
    return TermSettingsResponse(
        term_id=term.id,
        settings=_resolve_term_settings(term),
        defaults=TermSettingsPayload(**DEFAULT_TERM_SETTINGS),
    )


@router.patch("/terms/{term_id}/settings", response_model=TermSettingsResponse)
def update_term_settings(
    term_id: int,
    payload: TermSettingsUpdateRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> TermSettingsResponse:
    term = _get_term_for_user(db, term_id, user)
    current_cfg = dict(term.default_settings or {})
    updates: dict[str, Any] = {}
    for field_name in payload.model_fields_set:
        value = getattr(payload, field_name)
        if field_name != "random_seed" and value is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Setting '{field_name}' cannot be null.",
            )
        if field_name == "working_days":
            value = _validate_working_days(list(value))
            term.working_days = value
        elif field_name == "year_usual_slots":
            value = year_usual_slots_dict(normalize_year_usual_slots(value))
        elif field_name == "program_year_usual_slots":
            value = program_year_usual_slots_dict(normalize_program_year_usual_slots(value))
        current_cfg[field_name] = value
        updates[field_name] = value
    term.default_settings = current_cfg
    log_audit(
        db,
        actor_id=user.id,
        action="timetable_settings_update",
        entity_type="timetable_term",
        entity_id=term.id,
        details={"updates": updates},
    )
    db.commit()
    db.refresh(term)
    _invalidate_bind_cache(db)
    return TermSettingsResponse(
        term_id=term.id,
        settings=_resolve_term_settings(term),
        defaults=TermSettingsPayload(**DEFAULT_TERM_SETTINGS),
    )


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
            AuditLog.entity_type.in_(("timetable_term_workbook", "timetable_exam_workbook")),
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


# ------------------------------------------------------------------ optimistic concurrency & edit history


def _ensure_editable_and_current(
    version: TTVersion, expected_last_modified: str | None
) -> None:
    if version.status == "published":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot edit a published timetable. Unpublish this version first.",
        )
    current_token = version_last_modified_token(version)
    if expected_last_modified is not None and expected_last_modified != current_token:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This timetable version was modified since your view loaded. "
                "Refresh and try again."
            ),
        )


def _placement_to_dict(p: Placement) -> dict[str, Any]:
    return {
        "session_code": p.session_code,
        "occurrence": p.occurrence,
        "day": p.day,
        "start": p.start,
        "end": p.end,
        "room_code": p.room_code,
    }


def _dict_to_placement(d: dict[str, Any]) -> Placement:
    return Placement(
        session_code=str(d["session_code"]),
        occurrence=int(d["occurrence"]),
        day=int(d["day"]),
        start=int(d["start"]),
        end=int(d["end"]),
        room_code=str(d["room_code"]),
    )


def _apply_placement_delta(
    current: tuple[Placement, ...], updates: list[dict[str, Any]]
) -> tuple[Placement, ...]:
    by_ref = {
        (normalize_key(str(item["session_code"])), int(item["occurrence"])): _dict_to_placement(item)
        for item in updates
    }
    applied: list[Placement] = []
    matched: set[tuple[str, int]] = set()
    for p in current:
        ref = (normalize_key(p.session_code), p.occurrence)
        if ref in by_ref:
            applied.append(by_ref[ref])
            matched.add(ref)
        else:
            applied.append(p)
    if len(matched) != len(by_ref):
        raise ValueError("One or more placements in edit history no longer exist.")
    return tuple(applied)


def _parse_placement_ref(placement_ref: str) -> tuple[str, int]:
    raw = placement_ref.strip()
    if ":" in raw:
        head, tail = raw.rsplit(":", 1)
        if tail.isdigit():
            return head, int(tail)
    return raw, 0


def _serialize_quality_delta(qd) -> dict[str, Any]:
    return {
        "idle_periods_delta": qd.idle_periods_delta,
        "long_days_delta": qd.long_days_delta,
        "room_changes_delta": qd.room_changes_delta,
        "leaves_home_room": qd.leaves_home_room,
        "uses_home_room": qd.uses_home_room,
        "summary": list(qd.summary),
    }


@router.get("/terms/{term_id}/import/batches")
def list_term_import_batches(
    term_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List per-term workbook import batches (preview, committed, cancelled, expired)."""
    _get_term_for_user(db, term_id, user)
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
                "created_at": _iso_utc(batch.created_at),
                "committed_at": _iso_utc(batch.committed_at),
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
    term = _get_term_for_user(db, term_id, user)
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
    settings_changes = (
        compute_workbook_settings_changes(term, parsed.data, parsed.provided_settings_keys)
        if parsed.ok and parsed.data is not None
        else []
    )
    lecturer_match_candidates = (
        compute_preview_lecturer_match_candidates(
            db,
            [
                (t.name, getattr(t, "staff_id", None))
                for t in parsed.data.teachers.values()
            ],
        )
        if parsed.ok and parsed.data is not None
        else []
    )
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
        preview_payload={
            "term_id": term_id,
            "ok": parsed.ok,
            "workbook_hex": raw.hex(),
            "lecturer_match_candidates": lecturer_match_candidates,
        },
        expires_at=_utcnow() + timedelta(minutes=core_settings.IMPORT_PREVIEW_TTL_MINUTES),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    looks_like_exam = (not parsed.ok) and looks_like_bdu_flat_exam_sheet(raw)
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "status": batch.status,
        "ok": parsed.ok,
        "counts": counts,
        "errors": errors,
        "warnings": warnings,
        "settings_changes": settings_changes,
        "lecturer_match_candidates": lecturer_match_candidates,
        "looks_like_exam_sheet": looks_like_exam,
    }


@router.post("/terms/{term_id}/import/{batch_id}/confirm")
def confirm_term_workbook(
    term_id: int,
    batch_id: int,
    allow_delete: bool = Query(default=False),
    body: ConfirmImportRequest | None = None,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = _get_term_for_user(db, term_id, user)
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

    # Recompute fresh against current campus lecturers to prevent TOCTOU if another
    # faculty imported a similar lecturer between preview and confirm.
    fresh_candidates = compute_preview_lecturer_match_candidates(
        db,
        [
            (t.name, getattr(t, "staff_id", None))
            for t in parsed.data.teachers.values()
        ],
    )
    by_incoming: dict[str, dict[str, Any]] = {}
    for entry in list(payload.get("lecturer_match_candidates") or []):
        by_incoming[str(entry["incoming_name"]).strip().casefold()] = entry
    for entry in fresh_candidates:
        by_incoming[str(entry["incoming_name"]).strip().casefold()] = entry
    pending_candidates: list[dict[str, Any]] = list(by_incoming.values())
    raw_resolutions = (body.lecturer_resolutions or {}) if body is not None else {}
    resolutions_norm: dict[str, dict[str, Any]] = {}
    for raw_name, item in raw_resolutions.items():
        if item.action == "link":
            if item.campus_lecturer_id is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Resolution for '{raw_name}' with action='link' requires campus_lecturer_id.",
                )
            if db.get(TTCampusLecturer, item.campus_lecturer_id) is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Campus lecturer {item.campus_lecturer_id} not found for '{raw_name}'.",
                )
        resolutions_norm[raw_name.strip().casefold()] = {
            "action": item.action,
            "campus_lecturer_id": item.campus_lecturer_id,
        }

    unresolved = [
        str(c["incoming_name"])
        for c in pending_candidates
        if str(c["incoming_name"]).strip().casefold() not in resolutions_norm
    ]
    if unresolved:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Unresolved similar lecturer match(es) must be confirmed before importing: "
                + ", ".join(unresolved)
                + ". Provide lecturer_resolutions with action 'link' or 'create_new'."
            ),
        )

    effective_allow_delete = allow_delete or (body.allow_delete if body is not None else False)
    applied = upsert_import_data_into_term(
        db,
        term,
        parsed.data,
        import_batch_id=batch.id,
        allow_delete=effective_allow_delete,
        provided_settings_keys=parsed.provided_settings_keys,
        lecturer_resolutions=resolutions_norm or None,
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
    _invalidate_bind_cache(db)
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
    _get_term_for_user(db, term_id, user)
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

            snapshot = dict(job.settings_snapshot or {})
            data = load_term_import_data(db, term_id, settings_override=snapshot)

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
    exam_kind: str,
    time_limit_seconds: int,
    seed: int,
    actor_id: int,
    cancel_event: threading.Event,
) -> None:
    kind = normalize_exam_kind(exam_kind)
    try:
        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is None:
                return
            if job.status == "cancelled" or cancel_event.is_set():
                job.status = "cancelled"
                job.finished_at = _utcnow()
                db.commit()
                return
            job.status = "running"
            job.started_at = _utcnow()
            db.commit()
            data = load_term_exam_data(db, term_id, exam_kind=kind)

        result = solve_exams(
            data,
            time_limit_seconds=time_limit_seconds,
            random_seed=seed,
            cancel_event=cancel_event,
        )

        with session_factory() as db:
            job = db.get(TTGenerationJob, job_id)
            if job is None:
                return
            if (
                result.cancelled
                or result.status == "CANCELLED"
                or job.status == "cancelled"
                or cancel_event.is_set()
            ):
                job.status = "cancelled"
                job.diagnostics = list(result.diagnostics) or ["Exam generation was cancelled."]
                job.finished_at = _utcnow()
                db.commit()
                return
            if result.status not in {"OPTIMAL", "STAGE_OPTIMAL", "FEASIBLE"} or not result.placements:
                job.status = "failed"
                job.diagnostics = list(result.diagnostics)
                if not data.exams and not job.diagnostics:
                    job.diagnostics = [
                        f"No {kind} exams are configured for this term. Derive or add exams before generating."
                    ]
                job.error_message = job.diagnostics[0] if job.diagnostics else f"Solver returned {result.status}."
                job.finished_at = _utcnow()
                db.commit()
                return
            report = validate_exams(data, result.placements)
            version, _dropped = save_exam_version(
                db,
                term_id,
                result,
                report,
                exam_kind=kind,
                settings_snapshot=job.settings_snapshot,
                exam_snapshot=serialize_exam_import_data(data),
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


def _start_generation(
    db: Session,
    term: TTTerm,
    *,
    user: CurrentUser,
    time_limit_seconds: int | None,
    seed: int,
    action: str,
) -> TTGenerationJob:
    cfg = term.default_settings or {}
    fallback_limit = cfg.get("solver_time_limit_seconds")
    limit = int(
        time_limit_seconds
        if time_limit_seconds is not None
        else (fallback_limit if fallback_limit is not None else core_settings.SOLVER_TIME_LIMIT_SECONDS)
    )
    resolved = _resolve_term_settings(term).model_dump()
    snapshot = {
        **(term.default_settings or {}),
        **resolved,
        "solver_time_limit_seconds": limit,
        "random_seed": seed,
    }
    job = TTGenerationJob(
        term_id=term.id,
        schedule_type="class",
        status="queued",
        time_limit_seconds=limit,
        seed=seed,
        settings_snapshot=snapshot,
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
    term = _get_term_for_user(db, term_id, user)
    req = payload or GenerateRequest()
    term_seed = (term.default_settings or {}).get("random_seed")
    seed = (
        req.random_seed
        if req.random_seed is not None
        else (int(term_seed) if term_seed is not None else draw_seed())
    )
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
    term = _get_term_for_user(db, term_id, user)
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
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = db.get(TTGenerationJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    _get_term_for_user(db, job.term_id, user)
    completeness: dict[str, int] | None = None
    if job.status == "done" and job.version_id and job.schedule_type == "class":
        ver = db.get(TTVersion, job.version_id)
        if ver is not None:
            m = ver.metrics_json or {}
            req_sess = m.get("required_sessions")
            sch_sess = m.get("scheduled_sessions")
            unp_sess = m.get("unplaced_sessions")
            req_per = m.get("required_periods")
            sch_per = m.get("scheduled_periods")
            if all(isinstance(x, int) for x in (req_sess, sch_sess, unp_sess, req_per, sch_per)):
                completeness = {
                    "required_sessions": int(req_sess),
                    "scheduled_sessions": int(sch_sess),
                    "unplaced_sessions": int(unp_sess),
                    "required_periods": int(req_per),
                    "scheduled_periods": int(sch_per),
                }
            else:
                d = load_term_import_data(db, ver.term_id)
                pl = load_version_placements(db, ver.id)
                vm = version_metrics(d, pl)
                completeness = {
                    "required_sessions": int(vm["required_sessions"]),
                    "scheduled_sessions": int(vm["scheduled_sessions"]),
                    "unplaced_sessions": int(vm["unplaced_sessions"]),
                    "required_periods": int(vm["required_periods"]),
                    "scheduled_periods": int(vm["scheduled_periods"]),
                }
    return {
        "job_id": job.id,
        "term_id": job.term_id,
        "schedule_type": job.schedule_type,
        "exam_kind": job.exam_kind or ("mid" if job.schedule_type == "exam" else None),
        "status": job.status,
        "seed": job.seed,
        "version_id": job.version_id,
        "diagnostics": job.diagnostics,
        "error_message": job.error_message,
        "started_at": _iso_utc(job.started_at),
        "finished_at": _iso_utc(job.finished_at),
        "completeness": completeness,
    }


@router.post("/jobs/{job_id}/cancel")
def cancel_job(
    job_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = db.get(TTGenerationJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    _get_term_for_user(db, job.term_id, user)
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
    exam_kind: Literal["mid", "final"] | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    _get_term_for_user(db, term_id, user)
    stmt = select(TTVersion).where(
        TTVersion.term_id == term_id, TTVersion.schedule_type == schedule_type
    )
    if schedule_type == "exam" and exam_kind is not None:
        stmt = stmt.where(TTVersion.exam_kind == normalize_exam_kind(exam_kind))
    versions = list(db.scalars(stmt.order_by(TTVersion.exam_kind, TTVersion.version_number)))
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
            "exam_kind": (v.exam_kind or "mid") if v.schedule_type == "exam" else None,
            "version_number": v.version_number,
            "status": v.status,
            "seed": v.seed,
            "solver_status": v.solver_status,
            "objective_value": v.objective_value,
            "manually_edited": v.manually_edited,
            "published_at": _iso_utc(v.published_at),
            "violations_count": violation_counts.get(v.id, 0),
            "metrics": _summary_metrics(v.metrics_json),
        }
        for v in versions
    ]


@router.get("/versions/{version_id}")
def get_version(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    version = db.get(TTVersion, version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found.")
    _get_term_for_user(db, version.term_id, user)
    violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    exam_days_out: list[str] | None = None
    exam_slots_out: list[dict[str, Any]] | None = None
    exam_analytics: dict[str, Any] | None = None
    exam_meta: dict[str, Any] | None = None
    if version.schedule_type == "exam":
        data = load_exam_version_data(db, version)
        exam_data = data
        exams_by_code = {normalize_key(e.code): e for e in exam_data.exams}
        slots_by_code = {normalize_key(s.code): s for s in exam_data.slots}
        all_exam_days = effective_exam_days(exam_data)
        normal_exam_days = tuple(exam_data.settings.exam_days)
        day_order = {normalize_key(d): i for i, d in enumerate(all_exam_days)}
        slot_order = {normalize_key(s.code): (s.order, s.code) for s in exam_data.slots}
        raw_exam_placements = sorted(
            load_exam_version_placements(db, version.id),
            key=lambda p: (
                day_order.get(normalize_key(p.day), len(day_order)),
                slot_order.get(normalize_key(p.slot_code), (999999, p.slot_code)),
                p.exam_code,
            ),
        )
        placements = []
        for p in raw_exam_placements:
            ex = exams_by_code.get(normalize_key(p.exam_code))
            sl = slots_by_code.get(normalize_key(p.slot_code))
            placements.append(
                {
                    "exam_code": p.exam_code,
                    "course_code": ex.course_code if ex else "",
                    "course_name": ex.course_name if ex else p.exam_code,
                    "section_codes": list(ex.section_codes) if ex else [],
                    "common_group": ex.common_group if ex else "",
                    "invigilators": list(ex.invigilators) if ex else [],
                    "rest_day_exception": bool(ex.rest_day_exception) if ex else False,
                    "rest_day_exception_reason": ex.rest_day_exception_reason if ex else "",
                    "is_early_exception": is_early_exam_date(p.day, normal_exam_days),
                    "day": p.day,
                    "slot_code": p.slot_code,
                    "slot_label": sl.label if sl else p.slot_code,
                    "room_code": p.room_code,
                }
            )
        exam_days_out = list(all_exam_days)
        exam_slots_out = [
            {
                "code": s.code,
                "label": s.label,
                "order": s.order,
                "is_exception_only": bool(s.is_exception_only),
            }
            for s in sorted(exam_data.slots, key=lambda s: (s.order, s.code))
        ]
        exam_analytics = analyze_exam_schedule(exam_data, tuple(raw_exam_placements))
        exam_meta = {
            "exam_kind": version.exam_kind or exam_data.settings.exam_kind or "mid",
            "exam_duration_minutes": exam_data.settings.exam_duration_minutes,
            "min_rest_days": exam_data.settings.min_rest_days,
            "min_rest_days_hard": exam_data.settings.min_rest_days_hard,
            "year_usual_slots": year_usual_slots_dict(exam_data.settings.year_usual_slots),
            "program_year_usual_slots": program_year_usual_slots_dict(
                exam_data.settings.program_year_usual_slots
            ),
            "normal_exam_days": list(normal_exam_days),
        }
    else:
        data = load_term_import_data(db, version.term_id)
        placements = [
            enrich_class_placement(p, data)
            for p in load_version_placements(db, version.id)
        ]
    hist = serialize_version_history(db, version)
    resp: dict[str, Any] = {
        "id": version.id,
        "term_id": version.term_id,
        "schedule_type": version.schedule_type,
        "exam_kind": (version.exam_kind or "mid") if version.schedule_type == "exam" else None,
        "version_number": version.version_number,
        "status": version.status,
        "seed": version.seed,
        "solver_status": version.solver_status,
        "objective_value": version.objective_value,
        "manually_edited": version.manually_edited,
        "last_modified": hist["last_modified"],
        "can_undo": hist["can_undo"],
        "can_redo": hist["can_redo"],
        "history_limit": hist["history_limit"],
        "history_trimmed": hist["history_trimmed"],
        "trimmed_count": hist["trimmed_count"],
        "edit_history": hist["edit_history"],
        "settings": dict(version.settings_json or {}),
        "metrics": version.metrics_json,
        "placements": placements,
        "violations": [
            format_violation(v.kind, v.message, data, schedule_type=version.schedule_type)
            for v in violations
        ],
    }
    if exam_days_out is not None:
        resp["exam_days"] = exam_days_out
        resp["exam_slots"] = exam_slots_out
    if exam_meta is not None:
        resp.update(exam_meta)
    if exam_analytics is not None:
        resp.update(exam_analytics)
    return resp


@router.get("/versions/{version_id}/resources")
def get_version_resources(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List available section, teacher, and room keys for officer grid dropdowns."""
    version = db.get(TTVersion, version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found.")
    _get_term_for_user(db, version.term_id, user)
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
                "home_rooms": list(sec.effective_home_rooms),
                "reserved_slots": [
                    {
                        "day": rs.day,
                        "start": rs.start,
                        "end": rs.end,
                        "label": rs.label,
                    }
                    for rs in (sec.reserved_slots or ())
                ],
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
    room_disp_map = build_room_display_map(data.rooms)
    rooms = sorted(
        (
            {
                "key": r.code,
                "code": r.code,
                "display_name": room_disp_map.get(
                    normalize_key(r.code), room_display(r, r.code)
                ),
                "building": r.building,
                "room_type": r.room_type,
                "room_types": list(r.effective_room_types),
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
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return an officer BDU grid (same days/rows model as public grid) plus structured cells."""
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    _get_term_for_user(db, version.term_id, user)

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
        room_disp_map = build_room_display_map(data.rooms)
        label = room_disp_map.get(norm_key, room_display(room, room.code))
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
    paired_keys = paired_lab_keys(data)
    blocks_by_start = {
        b.start: b for b in data.time_blocks if b.kind == "teaching"
    }
    blocks_by_end = {
        b.end: b for b in data.time_blocks if b.kind == "teaching"
    }

    working_days = list(data.settings.working_days)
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

        if cell.kind == "reserved":
            cell_start_blk = data.time_blocks[row].code if 0 <= row < len(data.time_blocks) else ""
            res_label = cell.label or "Reserved"
            cells_by_pos[(row, col)] = {
                "type": "reserved",
                "day": cell.day,
                "start_block": cell_start_blk,
                "rowspan": cell.rowspan,
                "colspan": cell.colspan,
                "label": res_label,
                "lines": [res_label],
                "entries": [],
            }
            continue

        lines: list[str] = []
        cell_entries: list[dict[str, Any]] = []
        for idx, entry in enumerate(cell.entries):
            if idx:
                lines.append("")
            lines.extend(entry.lines)
            session = sessions_by_key.get(normalize_key(entry.session_code))
            start_blk = blocks_by_start.get(entry.start_minutes)
            end_blk = blocks_by_end.get(entry.end_minutes)
            pair_k = (session.pair_key or "").strip() if session else ""
            parallel_k = (session.parallel_lab_key or "").strip() if session else ""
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
                "pair_key": pair_k or None,
                "parallel_lab_key": parallel_k or None,
                "teacher_roles": (
                    {n: r for n, r in session.teacher_roles}
                    if (session and session.teacher_roles)
                    else {}
                ),
                "instructor_attends_lab": bool(session.instructor_attends_lab) if session else True,
                "is_lab_pair": bool(pair_k and normalize_key(pair_k) in paired_keys),
                "is_combined": bool(session and len(session.section_codes) > 1),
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

        cell_start_blk = data.time_blocks[row].code if 0 <= row < len(data.time_blocks) else ""
        cells_by_pos[(row, col)] = {
            "type": "session",
            "day": cell.day,
            "start_block": cell_start_blk,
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
            day_num = working_days[col - 1] if (col - 1) < len(working_days) else col
            if (row_idx, col) in cells_by_pos:
                row_cells.append(cells_by_pos[(row_idx, col)])
            elif (row_idx, col) not in covered:
                row_cells.append({"type": "empty", "day": day_num, "start_block": block.code})
        rows.append(row_cells)

    flat_cells.sort(key=lambda c: (c["day"], c["start"], c["session_code"], c["occurrence"]))

    hist = serialize_version_history(db, version)
    return {
        "version_id": version.id,
        "term_id": version.term_id,
        "term_name": term.name if term else "",
        "version_number": version.version_number,
        "status": version.status,
        "manually_edited": bool(version.manually_edited),
        "last_modified": hist["last_modified"],
        "can_undo": hist["can_undo"],
        "can_redo": hist["can_redo"],
        "kind": norm_kind,
        "key": resolved_code,
        "label": label,
        "days": days,
        "day_numbers": working_days,
        "rows": rows,
        "cells": flat_cells,
    }


@router.get("/versions/{version_id}/sessions/{placement_ref}/feasible-moves")
def get_feasible_moves(
    version_id: int,
    placement_ref: str,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute all valid destination slots, ranked rooms, blocking reasons, and swap options."""
    t0 = time.perf_counter()
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    _get_term_for_user(db, version.term_id, user)

    session_code, occurrence = _parse_placement_ref(placement_ref)
    last_modified = version_last_modified_token(version)
    t_load0 = time.perf_counter()
    data, current, cache_hit = _get_cached_version_problem(db, version, last_modified)
    load_ms = round((time.perf_counter() - t_load0) * 1000.0, 2)
    sessions_by_key = {normalize_key(s.code): s for s in data.sessions}
    primary_sess = sessions_by_key.get(normalize_key(session_code))
    primary_place = next(
        (
            p
            for p in current
            if normalize_key(p.session_code) == normalize_key(session_code)
            and p.occurrence == occurrence
        ),
        None,
    )
    if primary_sess is None or primary_place is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Session placement '{placement_ref}' not found in version {version_id}.",
        )

    partner_idx = find_pair_partner_index(data, current, primary_place.session_code, primary_place.occurrence)
    is_lab_pair = partner_idx is not None
    is_combined = len(primary_sess.section_codes) > 1
    unit_description: str | None = None
    if is_lab_pair:
        unit_description = "Moves G1 and G2 labs together (back-to-back in the same lab room)"
    elif is_combined:
        unit_description = f"Combined session ({len(primary_sess.section_codes)} sections move together)"

    if version.status == "published":
        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "version_id": version.id,
            "last_modified": last_modified,
            "locked": True,
            "lock_reason": "This timetable version is published. Unpublish it first to make manual changes.",
            "session_code": primary_place.session_code,
            "occurrence": primary_place.occurrence,
            "course_name": _course_name(data, primary_sess),
            "session_type": _short_type(primary_sess),
            "is_lab_pair": is_lab_pair,
            "partner_session_code": current[partner_idx].session_code if partner_idx is not None else None,
            "is_combined": is_combined,
            "unit_description": unit_description,
            "has_any_valid_move": False,
            "has_any_valid_swap": False,
            "blocking_summary": [],
            "slots": [],
            "compute_ms": total_ms,
            "timings_ms": {
                "load_ms": load_ms,
                "compute_ms": 0.0,
                "serialize_ms": 0.0,
                "total_ms": total_ms,
                "cache_hit": cache_hit,
            },
        }

    t_comp0 = time.perf_counter()
    feas = compute_feasible_moves(
        data,
        current,
        session_code=primary_place.session_code,
        occurrence=primary_place.occurrence,
        include_swaps=True,
    )
    compute_ms = round((time.perf_counter() - t_comp0) * 1000.0, 2)
    t_ser0 = time.perf_counter()

    slots_out: list[dict[str, Any]] = []
    for slot in feas.slots:
        if (
            feas.is_lab_pair
            and slot.partner_start_minute is not None
            and slot.partner_end_minute is not None
        ):
            span_start = min(slot.start_minute, slot.partner_start_minute)
            span_end = max(slot.end_minute, slot.partner_end_minute)
            unit_time_label = format_time_range(data, span_start, span_end)
        else:
            unit_time_label = format_time_range(data, slot.start_minute, slot.end_minute)

        valid_rooms_out = [
            {
                "room_code": vr.room_code,
                "room_display": _room_display(data, vr.room_code),
                "is_home_room": vr.is_home_room,
                "is_current_room": vr.is_current_room,
                "quality_delta": _serialize_quality_delta(vr.quality_delta),
            }
            for vr in slot.valid_rooms
        ]
        reasons_out = [
            format_violation(r.kind, r.message, data)
            for r in slot.blocking_reasons
        ]
        swaps_out = []
        for sc in slot.swap_candidates:
            other_place = Placement(
                session_code=sc.session_code,
                occurrence=sc.occurrence,
                day=sc.day,
                start=sc.start,
                end=sc.end,
                room_code=sc.room_code,
            )
            enriched = enrich_class_placement(other_place, data)
            swaps_out.append(
                {
                    **enriched,
                    "quality_delta": _serialize_quality_delta(sc.quality_delta),
                }
            )

        slots_out.append(
            {
                "day": slot.day,
                "day_name": day_name(slot.day),
                "start_block": slot.start_block,
                "start_minute": slot.start_minute,
                "end_minute": slot.end_minute,
                "time_label": unit_time_label,
                "primary_start_block": slot.primary_start_block,
                "partner_start_block": slot.partner_start_block,
                "is_current": slot.is_current,
                "valid": slot.valid,
                "valid_rooms": valid_rooms_out,
                "blocking_reasons": reasons_out,
                "swap_candidates": swaps_out,
            }
        )

    serialize_ms = round((time.perf_counter() - t_ser0) * 1000.0, 2)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "version_id": version.id,
        "last_modified": last_modified,
        "locked": False,
        "lock_reason": None,
        "session_code": feas.session_code,
        "occurrence": feas.occurrence,
        "course_name": _course_name(data, primary_sess),
        "session_type": _short_type(primary_sess),
        "is_lab_pair": feas.is_lab_pair,
        "partner_session_code": feas.partner_session_code,
        "is_combined": feas.is_combined,
        "unit_description": unit_description,
        "has_any_valid_move": feas.has_any_valid_move,
        "has_any_valid_swap": feas.has_any_valid_swap,
        "blocking_summary": [
            {"kind": kind, "rule_label": rule_label(kind), "count": cnt}
            for kind, cnt in feas.blocking_summary
        ],
        "slots": slots_out,
        "compute_ms": elapsed_ms,
        "timings_ms": {
            "load_ms": load_ms,
            "compute_ms": compute_ms,
            "serialize_ms": serialize_ms,
            "total_ms": elapsed_ms,
            "cache_hit": cache_hit,
        },
    }


@router.get("/versions/{version_id}/history")
def get_version_history(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return manual edit history and undo/redo state for one class version."""
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    _get_term_for_user(db, version.term_id, user)
    return {"version_id": version.id, **serialize_version_history(db, version)}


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
    _get_term_for_user(db, version.term_id, user)
    _ensure_editable_and_current(version, payload.expected_last_modified)

    data = load_term_import_data(db, version.term_id)
    current = load_version_placements(db, version.id)
    partner_idx = (
        find_pair_partner_index(data, current, payload.session_code, payload.occurrence)
        if payload.move_pair
        else None
    )

    moved_pair = False
    resolved_primary_block = payload.start_block
    resolved_partner_block = payload.partner_start_block
    partner_code: str | None = None

    try:
        if partner_idx is not None:
            moved_pair = True
            partner_place = current[partner_idx]
            partner_code = partner_place.session_code
            sessions_by_key = {normalize_key(s.code): s for s in data.sessions}
            primary_sess = sessions_by_key[normalize_key(payload.session_code)]
            partner_sess = sessions_by_key[normalize_key(partner_place.session_code)]

            if resolved_partner_block is None:
                clicked_idx = next(
                    (
                        i
                        for i, b in enumerate(data.time_blocks)
                        if b.kind == "teaching"
                        and normalize_key(b.code) == normalize_key(payload.start_block)
                    ),
                    None,
                )
                if clicked_idx is None:
                    raise ValueError(f"Unknown teaching block '{payload.start_block}'.")
                lunch_blocks = tuple(b for b in data.time_blocks if b.kind == "lunch")
                p_idx, q_idx, win_reasons = resolve_pair_window(
                    data.time_blocks,
                    clicked_idx,
                    primary_sess,
                    partner_sess,
                    lunch_blocks,
                    data.settings.band_mode,
                )
                if p_idx is None or q_idx is None:
                    kinds = list(dict.fromkeys(r.kind for r in win_reasons))
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail={
                            "message": "Manual move rejected due to constraint violations; stored timetable unchanged.",
                            "violation_kinds": kinds,
                            "rule_labels": [rule_label(k) for k in kinds],
                            "violations": [format_violation(r.kind, r.message, data) for r in win_reasons],
                        },
                    )
                resolved_primary_block = data.time_blocks[p_idx].code
                resolved_partner_block = data.time_blocks[q_idx].code

            adjusted = move_lab_pair(
                data,
                current,
                session_code=payload.session_code,
                occurrence=payload.occurrence,
                day=payload.day,
                primary_start_block=resolved_primary_block,
                partner_start_block=resolved_partner_block,
                room_code=payload.room_code,
            )
        else:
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

    before_items: list[Placement] = []
    after_items: list[Placement] = []
    for old_p, new_p in zip(current, adjusted.placements):
        if old_p != new_p:
            before_items.append(old_p)
            after_items.append(new_p)

    if moved_pair and partner_code is not None and resolved_partner_block is not None:
        display_msg = format_lab_pair_move_success(
            data,
            payload.session_code,
            partner_code,
            payload.day,
            resolved_primary_block,
            resolved_partner_block,
            payload.room_code,
        )
    else:
        display_msg = format_move_success(
            data,
            payload.session_code,
            payload.day,
            resolved_primary_block,
            payload.room_code,
        )

    metrics = version_metrics(data, adjusted.placements)
    replace_version_placements(
        db,
        version,
        adjusted.placements,
        adjusted.report,
        manually_edited=True,
        metrics=metrics,
    )
    if before_items:
        record_manual_edit_row(
            db,
            version,
            op="move_pair" if moved_pair else "move",
            summary=display_msg,
            actor_id=user.id,
            before_dicts=[_placement_to_dict(p) for p in before_items],
            after_dicts=[_placement_to_dict(p) for p in after_items],
        )
    else:
        bump_version_revision(version)

    log_audit(
        db,
        actor_id=user.id,
        action="timetable_manual_edit",
        entity_type="timetable_version",
        entity_id=version.id,
        details={
            "op": "move_pair" if moved_pair else "move",
            "session_code": payload.session_code,
            "partner_session_code": partner_code,
            "day": payload.day,
            "start_block": resolved_primary_block,
            "partner_start_block": resolved_partner_block,
            "room_code": payload.room_code,
            "violations": 0,
        },
    )
    db.commit()
    hist = serialize_version_history(db, version)
    return {
        "ok": True,
        "version_id": version.id,
        "moved_pair": moved_pair,
        "display_message": display_msg,
        "last_modified": hist["last_modified"],
        "can_undo": hist["can_undo"],
        "can_redo": hist["can_redo"],
        "history_limit": hist["history_limit"],
        "history_trimmed": hist["history_trimmed"],
        "trimmed_count": hist["trimmed_count"],
        "edit_history": hist["edit_history"],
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
    _get_term_for_user(db, version.term_id, user)
    _ensure_editable_and_current(version, payload.expected_last_modified)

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

    before_items: list[Placement] = []
    after_items: list[Placement] = []
    for old_p, new_p in zip(current, adjusted.placements):
        if old_p != new_p:
            before_items.append(old_p)
            after_items.append(new_p)

    display_msg = format_swap_success(
        data,
        payload.first_session_code,
        payload.second_session_code,
    )
    metrics = version_metrics(data, adjusted.placements)
    replace_version_placements(
        db,
        version,
        adjusted.placements,
        adjusted.report,
        manually_edited=True,
        metrics=metrics,
    )
    if before_items:
        record_manual_edit_row(
            db,
            version,
            op="swap",
            summary=display_msg,
            actor_id=user.id,
            before_dicts=[_placement_to_dict(p) for p in before_items],
            after_dicts=[_placement_to_dict(p) for p in after_items],
        )
    else:
        bump_version_revision(version)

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
    hist = serialize_version_history(db, version)
    return {
        "ok": True,
        "version_id": version.id,
        "display_message": display_msg,
        "last_modified": hist["last_modified"],
        "can_undo": hist["can_undo"],
        "can_redo": hist["can_redo"],
        "history_limit": hist["history_limit"],
        "history_trimmed": hist["history_trimmed"],
        "trimmed_count": hist["trimmed_count"],
        "edit_history": hist["edit_history"],
        "violation_kinds": [],
        "violations": [],
    }


@router.post("/versions/{version_id}/undo")
def undo_manual_edit(
    version_id: int,
    payload: UndoRedoRequest | None = None,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Undo the most recent manual move or swap on a draft class version."""
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    _get_term_for_user(db, version.term_id, user)
    req = payload or UndoRedoRequest()
    _ensure_editable_and_current(version, req.expected_last_modified)

    entry = get_next_undo_row(db, version.id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nothing to undo.")

    data = load_term_import_data(db, version.term_id)
    current = load_version_placements(db, version.id)
    try:
        reverted = _apply_placement_delta(current, entry.before_json)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    report = validate(data, reverted)
    if not report.ok:
        kinds = list(dict.fromkeys(v.kind for v in report.violations))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Cannot undo this change because it would violate current constraints.",
                "violation_kinds": kinds,
                "rule_labels": [rule_label(k) for k in kinds],
                "violations": [format_violation(v.kind, v.message, data) for v in report.violations],
            },
        )

    still_edited = mark_edit_undone(db, version, entry)

    metrics = version_metrics(data, reverted)
    replace_version_placements(
        db,
        version,
        reverted,
        report,
        manually_edited=still_edited,
        metrics=metrics,
    )
    log_audit(
        db,
        actor_id=user.id,
        action="timetable_undo",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"reverted_seq": entry.seq, "summary": entry.summary},
    )
    db.commit()
    hist = serialize_version_history(db, version)
    return {
        "ok": True,
        "version_id": version.id,
        "display_message": f"Undid: {entry.summary or 'manual edit'}",
        "last_modified": hist["last_modified"],
        "can_undo": hist["can_undo"],
        "can_redo": hist["can_redo"],
        "history_limit": hist["history_limit"],
        "history_trimmed": hist["history_trimmed"],
        "trimmed_count": hist["trimmed_count"],
        "edit_history": hist["edit_history"],
    }


@router.post("/versions/{version_id}/redo")
def redo_manual_edit(
    version_id: int,
    payload: UndoRedoRequest | None = None,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Redo the next undone manual move or swap on a draft class version."""
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    _get_term_for_user(db, version.term_id, user)
    req = payload or UndoRedoRequest()
    _ensure_editable_and_current(version, req.expected_last_modified)

    entry = get_next_redo_row(db, version.id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Nothing to redo.")

    data = load_term_import_data(db, version.term_id)
    current = load_version_placements(db, version.id)
    try:
        reapplied = _apply_placement_delta(current, entry.after_json)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    report = validate(data, reapplied)
    if not report.ok:
        kinds = list(dict.fromkeys(v.kind for v in report.violations))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Cannot redo this change because it would violate current constraints.",
                "violation_kinds": kinds,
                "rule_labels": [rule_label(k) for k in kinds],
                "violations": [format_violation(v.kind, v.message, data) for v in report.violations],
            },
        )

    mark_edit_redone(db, version, entry)

    metrics = version_metrics(data, reapplied)
    replace_version_placements(
        db,
        version,
        reapplied,
        report,
        manually_edited=True,
        metrics=metrics,
    )
    log_audit(
        db,
        actor_id=user.id,
        action="timetable_redo",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"reapplied_seq": entry.seq, "summary": entry.summary},
    )
    db.commit()
    hist = serialize_version_history(db, version)
    return {
        "ok": True,
        "version_id": version.id,
        "display_message": f"Redid: {entry.summary or 'manual edit'}",
        "last_modified": hist["last_modified"],
        "can_undo": hist["can_undo"],
        "can_redo": hist["can_redo"],
        "history_limit": hist["history_limit"],
        "history_trimmed": hist["history_trimmed"],
        "trimmed_count": hist["trimmed_count"],
        "edit_history": hist["edit_history"],
    }


@router.post("/versions/{version_id}/publish")
def publish_version_endpoint(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.get(TTVersion, version_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found.")
    _get_term_for_user(db, existing.term_id, user)
    try:
        version = publish_version(db, version_id, actor_id=user.id, record_audit=True)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CrossFacultyConflictError as exc:
        kinds = list(dict.fromkeys(v.kind for v in exc.report.violations))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": str(exc),
                "violation_kinds": kinds,
                "rule_labels": [rule_label(k) for k in kinds],
                "violations": [
                    format_violation(v.kind, v.message, None, schedule_type=exc.schedule_type)
                    for v in exc.report.violations
                ],
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    _invalidate_bind_cache(db)
    return {
        "id": version.id,
        "status": version.status,
        "version_number": version.version_number,
        "last_modified": version_last_modified_token(version),
    }


@router.post("/versions/{version_id}/unpublish")
def unpublish_version_endpoint(
    version_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.get(TTVersion, version_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found.")
    _get_term_for_user(db, existing.term_id, user)
    try:
        version = unpublish_version(db, version_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    bump_version_revision(version)
    log_audit(
        db,
        actor_id=user.id,
        action="timetable_unpublish",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"term_id": version.term_id, "version_number": version.version_number},
    )
    db.commit()
    _invalidate_bind_cache(db)
    return {
        "id": version.id,
        "status": version.status,
        "version_number": version.version_number,
        "last_modified": version_last_modified_token(version),
    }


PdfScope = Literal["full", "sections", "teachers", "rooms"]


@router.get("/versions/{version_id}/export/pdf")
def export_version_pdf(
    version_id: int,
    scope: PdfScope | None = Query(default=None),
    sections: bool | None = Query(default=None),
    teachers: bool | None = Query(default=None),
    rooms: bool | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> Response:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "class":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class version not found.")
    _get_term_for_user(db, version.term_id, user)
    stored_violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if stored_violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Export refused: version has {len(stored_violations)} stored violation(s).",
        )
    if scope is not None:
        opts = ExportOptions.from_scope(scope)
        effective_scope = scope
    elif any(flag is not None for flag in (sections, teachers, rooms)):
        opts = ExportOptions(
            sections=bool(sections),
            teachers=bool(teachers),
            rooms=bool(rooms),
        )
        effective_scope = "custom"
    else:
        opts = ExportOptions.from_scope("full")
        effective_scope = "full"

    is_draft = version.status != "published"
    data = load_term_import_data(db, version.term_id)
    placements = load_version_placements(db, version.id)
    try:
        blob = export_pdf(
            data,
            placements,
            opts,
            version=version.version_number,
            is_draft=is_draft,
            faculty_name=_get_faculty_name(db, version.term_id),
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
        details={
            "format": "pdf",
            "scope": effective_scope,
            "sections": opts.sections,
            "teachers": opts.teachers,
            "rooms": opts.rooms,
            "is_draft": is_draft,
        },
    )
    db.commit()
    filename = (
        f"timetable_v{version.version_number}.pdf"
        if effective_scope in {"full", "custom"}
        else f"timetable_v{version.version_number}_{effective_scope}.pdf"
    )
    return Response(
        content=blob,
        media_type=PDF_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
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
    _get_term_for_user(db, version.term_id, user)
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
        blob = export_excel(
            data,
            placements,
            version=version.version_number,
            faculty_name=_get_faculty_name(db, version.term_id),
        )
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


@router.get("/exams/template")
def download_exam_template(
    _user: CurrentUser = Depends(_officer),
) -> Response:
    """Download a blank 4-sheet Exam Excel template (.xlsx)."""
    return Response(
        content=exam_template_bytes(),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": 'attachment; filename="bdu_exam_template.xlsx"'},
    )


@router.get("/terms/{term_id}/exams/import/batches")
def list_term_exam_import_batches(
    term_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List per-term exam workbook import batches."""
    _get_term_for_user(db, term_id, user)
    cleanup_expired_previews(db)
    batches = list(
        db.scalars(
            select(ImportBatch)
            .where(ImportBatch.kind == "timetable_exam_workbook")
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
                "created_at": _iso_utc(batch.created_at),
                "committed_at": _iso_utc(batch.committed_at),
            }
        )
    return out


@router.post("/terms/{term_id}/exams/import/preview")
async def preview_exam_workbook(
    term_id: int,
    file: UploadFile = File(...),
    exam_kind: Literal["mid", "final"] = Query(default="mid"),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Upload and preview a 4-sheet Exam Excel workbook before committing."""
    term = _get_term_for_user(db, term_id, user)
    kind = normalize_exam_kind(exam_kind)
    raw = await file.read()
    filename = file.filename or ""
    try:
        validate_upload(raw, filename)
    except UploadLimitError as exc:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    from datetime import timedelta
    from sqlalchemy.orm import selectinload

    cleanup_expired_previews(db)
    term_sections = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == term_id)
        )
    )
    term_rooms = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term_id)))
    kind_cfg = get_exam_kind_config(term, kind)
    parsed = read_exam_workbook(
        raw,
        term_sections=term_sections,
        term_rooms=term_rooms,
        term_settings=kind_cfg,
    )
    errors = [issue.as_dict() for issue in parsed.errors]
    warnings = [issue.as_dict() for issue in parsed.warnings]

    batch = ImportBatch(
        kind="timetable_exam_workbook",
        filename=filename,
        uploaded_by=user.id,
        status="preview",
        counts={**parsed.counts, "term_id": term_id, "exam_kind": kind},
        preview_payload={
            "term_id": term_id,
            "exam_kind": kind,
            "ok": parsed.ok,
            "workbook_hex": raw.hex(),
        },
        expires_at=_utcnow() + timedelta(minutes=core_settings.IMPORT_PREVIEW_TTL_MINUTES),
    )
    db.add(batch)
    db.commit()
    db.refresh(batch)
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "exam_kind": kind,
        "status": batch.status,
        "ok": parsed.ok,
        "counts": parsed.counts,
        "errors": errors,
        "warnings": warnings,
        "exam_days": parsed.exam_days,
        "slots": parsed.slots,
        "exams": parsed.exams,
    }


@router.post("/terms/{term_id}/exams/import/{batch_id}/confirm")
def confirm_exam_workbook(
    term_id: int,
    batch_id: int,
    allow_delete: bool = Query(default=False),
    exam_kind: Literal["mid", "final"] | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Commit a previously previewed exam workbook into the term."""
    term = _get_term_for_user(db, term_id, user)
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.kind != "timetable_exam_workbook":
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
            detail="Cannot commit an exam workbook that has validation errors.",
        )

    from sqlalchemy.orm import selectinload

    kind = normalize_exam_kind(exam_kind or payload.get("exam_kind") or "mid")
    raw = bytes.fromhex(payload["workbook_hex"])
    term_sections = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == term_id)
        )
    )
    term_rooms = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term_id)))
    parsed = read_exam_workbook(
        raw,
        term_sections=term_sections,
        term_rooms=term_rooms,
        term_settings=get_exam_kind_config(term, kind),
    )
    if not parsed.ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Exam workbook is invalid.")

    applied = upsert_exam_workbook_into_term(
        db,
        term,
        parsed,
        exam_kind=kind,
        import_batch_id=batch.id,
        allow_delete=allow_delete,
    )
    warnings = list(applied.pop("warnings", []))
    merged_counts = {**_public_batch_counts(batch.counts), **applied}
    batch.status = "committed"
    batch.committed_at = _utcnow()
    batch.counts = {**merged_counts, "term_id": term_id}
    batch.preview_payload = None
    log_audit(
        db,
        actor_id=user.id,
        action="exam_import_commit",
        entity_type="timetable_exam_workbook",
        entity_id=batch.id,
        details={
            "term_id": term_id,
            "exam_kind": kind,
            "filename": batch.filename,
            "counts": merged_counts,
        },
    )
    db.commit()
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "exam_kind": kind,
        "status": batch.status,
        "counts": merged_counts,
        "warnings": warnings,
    }


@router.post("/terms/{term_id}/exams/import/{batch_id}/cancel")
def cancel_exam_workbook(
    term_id: int,
    batch_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cancel a pending exam workbook preview server-side."""
    _get_term_for_user(db, term_id, user)
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.kind != "timetable_exam_workbook":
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
        action="exam_import_cancel",
        entity_type="timetable_exam_workbook",
        entity_id=batch.id,
        details={"term_id": term_id, "filename": batch.filename},
    )
    db.commit()
    return {
        "batch_id": batch.id,
        "term_id": term_id,
        "status": batch.status,
    }


@router.post("/terms/{term_id}/exams/from-offerings/preview")
def preview_exams_from_offerings(
    term_id: int,
    exam_kind: Literal["mid", "final"] = Query(default="mid"),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Preview an exam list derived from the term's class lecture offerings (does not save)."""
    term = _get_term_for_user(db, term_id, user)
    return derive_exams_from_offerings(db, term, exam_kind=exam_kind)


@router.post("/terms/{term_id}/exams/from-offerings/confirm")
def confirm_exams_from_offerings(
    term_id: int,
    payload: FromOfferingsConfirmRequest | None = None,
    allow_delete: bool = Query(default=False),
    exam_kind: Literal["mid", "final"] = Query(default="mid"),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Commit the exam list derived from class lecture offerings into the term."""
    term = _get_term_for_user(db, term_id, user)
    kind = normalize_exam_kind((payload.exam_kind if payload and payload.exam_kind else None) or exam_kind)
    derived = derive_exams_from_offerings(db, term, exam_kind=kind)
    if not derived["exams"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No class lecture offerings found on this term to derive exams from.",
        )

    kind_cfg = get_exam_kind_config(term, kind)
    existing_days = list(kind_cfg.get("exam_days") or [])
    if not existing_days:
        if kind == "final":
            # 12 non-Sunday Ethiopian days in Tir 2019 (04/05..17/05 skipping Sundays 09/05 & 16/05)
            existing_days = [
                "4/5/2019",
                "5/5/2019",
                "6/5/2019",
                "7/5/2019",
                "8/5/2019",
                "10/5/2019",
                "11/5/2019",
                "12/5/2019",
                "13/5/2019",
                "14/5/2019",
                "15/5/2019",
                "17/5/2019",
            ]
        else:
            # 7 non-Sunday Ethiopian days in Hidar 2019 (skipping Sunday 13/3/2019)
            existing_days = [
                "7/3/2019",
                "8/3/2019",
                "9/3/2019",
                "10/3/2019",
                "11/3/2019",
                "14/3/2019",
                "15/3/2019",
            ]
    existing_slots = list(
        db.scalars(
            select(TTExamSlot)
            .where(TTExamSlot.term_id == term_id, TTExamSlot.exam_kind == kind)
            .order_by(TTExamSlot.sort_order, TTExamSlot.id)
        )
    )
    if existing_slots:
        slots_payload = [
            {
                "code": s.code,
                "label": s.label,
                "sort_order": s.sort_order,
                "start_minute": s.start_minute,
                "duration_minutes": s.duration_minutes,
                "is_exception_only": bool(s.is_exception_only),
            }
            for s in existing_slots
        ]
    elif kind == "final":
        slots_payload = [
            {
                "code": "AM",
                "label": "Morning (2:30-5:30 EC)",
                "sort_order": 0,
                "start_minute": 510,
                "duration_minutes": 180,
                "is_exception_only": False,
            },
            {
                "code": "EX4",
                "label": "Late Morning Exception (4:00-7:00 EC)",
                "sort_order": 1,
                "start_minute": 600,
                "duration_minutes": 180,
                "is_exception_only": True,
            },
            {
                "code": "PM",
                "label": "Afternoon (8:00-11:00 EC)",
                "sort_order": 2,
                "start_minute": 840,
                "duration_minutes": 180,
                "is_exception_only": False,
            },
        ]
    else:
        slots_payload = [
            {
                "code": "AM",
                "label": "Morning (2:30-4:00 EC)",
                "sort_order": 0,
                "start_minute": 510,
                "duration_minutes": 90,
                "is_exception_only": False,
            },
            {
                "code": "EX4",
                "label": "Late Morning Exception (4:00-5:30 EC)",
                "sort_order": 1,
                "start_minute": 600,
                "duration_minutes": 90,
                "is_exception_only": True,
            },
            {
                "code": "PM",
                "label": "Afternoon (8:00-9:30 EC)",
                "sort_order": 2,
                "start_minute": 840,
                "duration_minutes": 90,
                "is_exception_only": False,
            },
        ]

    req = payload or FromOfferingsConfirmRequest()
    excluded_keys = {normalize_key(c) for c in req.excluded_codes if c.strip()}
    cg_ov = {normalize_key(k): v.strip() for k, v in req.common_group_overrides.items()}
    allowed_ov = {
        normalize_key(k): [s.strip() for s in v if s.strip()]
        for k, v in req.allowed_slots_overrides.items()
    }
    cg_slot_choices = {
        normalize_key(k): v.strip()
        for k, v in req.common_group_slot_choices.items()
        if k.strip() and v.strip()
    }
    fd_ov = {
        normalize_key(k): ((v or "").strip() or None)
        for k, v in req.fixed_day_overrides.items()
    }
    fs_ov = {
        normalize_key(k): ((v or "").strip() or None)
        for k, v in req.fixed_slot_overrides.items()
    }
    valid_day_keys = {normalize_key(d) for d in existing_days}
    valid_slot_keys = {normalize_key(str(s["code"])) for s in slots_payload}

    final_exams: list[dict[str, Any]] = []
    common_groups_used: set[str] = set()
    for item in derived["exams"]:
        ek = normalize_key(item["code"])
        if ek in excluded_keys:
            continue
        updated = dict(item)
        if ek in cg_ov:
            updated["common_group"] = cg_ov[ek]
        cg_key = normalize_key(str(updated.get("common_group") or ""))
        if cg_key and cg_key in cg_slot_choices:
            chosen_slot = cg_slot_choices[cg_key]
            if normalize_key(chosen_slot) not in valid_slot_keys:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unknown chosen slot '{chosen_slot}' for common group '{updated['common_group']}'.",
                )
            updated["allowed_slots"] = [chosen_slot]
        if ek in allowed_ov:
            for sc in allowed_ov[ek]:
                if normalize_key(sc) not in valid_slot_keys:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Unknown allowed slot '{sc}' for exam '{item['code']}'.",
                    )
            updated["allowed_slots"] = allowed_ov[ek]
        if ek in fd_ov:
            fday = fd_ov[ek]
            if fday is not None:
                in_normal = any(same_exam_day(fday, d) for d in existing_days)
                if not in_normal and not is_early_exam_date(fday, tuple(existing_days)):
                    ed_pin = try_parse_ethiopian_date(fday)
                    if ed_pin is not None and ethiopian_weekday(ed_pin) == "Sunday":
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Fixed day '{fday}' for exam '{item['code']}' falls on Sunday. Sunday exams are not allowed.",
                        )
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Fixed day '{fday}' for exam '{item['code']}' must be in exam_days or a valid non-Sunday date before the exam period.",
                    )
            updated["fixed_day"] = fday
        if ek in fs_ov:
            fslot = fs_ov[ek]
            if fslot is not None and normalize_key(fslot) not in valid_slot_keys:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Fixed slot '{fslot}' for exam '{item['code']}' is not in exam slots.",
                )
            updated["fixed_slot_code"] = fslot
        if updated.get("common_group"):
            common_groups_used.add(normalize_key(str(updated["common_group"])))
        final_exams.append(updated)

    if not final_exams:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="All derived exams were excluded; at least one exam is required.",
        )

    counts = {
        "exams": len(final_exams),
        "sections": len({it["section_codes"][0] for it in final_exams}),
        "common_groups": len(common_groups_used),
    }
    parsed = ParsedExamWorkbook(
        ok=True,
        errors=[],
        warnings=[],
        settings_updates={
            "exam_duration_minutes": int(kind_cfg.get("exam_duration_minutes", 180 if kind == "final" else 90)),
            "min_rest_days": int(kind_cfg.get("min_rest_days", 1 if kind == "final" else 0)),
            "min_rest_days_hard": bool(kind_cfg.get("min_rest_days_hard", kind == "final")),
        },
        exam_days=existing_days,
        slots=slots_payload,
        invigilators=[],
        exams=final_exams,
        counts=counts,
    )
    applied = upsert_exam_workbook_into_term(
        db, term, parsed, exam_kind=kind, allow_delete=allow_delete
    )
    warnings = list(applied.pop("warnings", []))
    log_audit(
        db,
        actor_id=user.id,
        action="exam_from_offerings_commit",
        entity_type="timetable_term",
        entity_id=term_id,
        details={
            "exam_kind": kind,
            "counts": applied,
            "common_groups": counts["common_groups"],
            "excluded": len(derived["exams"]) - len(final_exams),
        },
    )
    db.commit()
    return {
        "term_id": term_id,
        "exam_kind": kind,
        "counts": {**applied, "common_groups": counts["common_groups"]},
        "warnings": warnings,
    }


@router.post("/terms/{term_id}/exams/validate-sheet")
async def validate_bdu_exam_sheet(
    term_id: int,
    file: UploadFile = File(...),
    save_as_draft: bool = Query(default=False),
    duration_minutes: int | None = Query(default=None, ge=15, le=480),
    exam_kind: Literal["mid", "final"] = Query(default="mid"),
    period_start: str | None = Query(default=None),
    period_end: str | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Validate a BDU flat mid/final exam Excel sheet (read-only by default; optionally saves as a draft version)."""
    term = _get_term_for_user(db, term_id, user)
    kind = normalize_exam_kind(exam_kind)
    raw = await file.read()
    filename = file.filename or ""
    try:
        validate_upload(raw, filename)
    except UploadLimitError as exc:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    from sqlalchemy.orm import selectinload

    term_sections = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == term_id)
        )
    )
    term_rooms = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term_id)))
    kind_cfg = get_exam_kind_config(term, kind)
    year_match = re.search(r"\b(19\d{2}|20\d{2})\b", term.academic_year or "")
    expected_year = int(year_match.group(1)) if year_match else None
    effective_duration = (
        duration_minutes
        if duration_minutes is not None
        else int(kind_cfg.get("exam_duration_minutes", 180 if kind == "final" else 90))
    )
    year_usual_slots = normalize_year_usual_slots(
        kind_cfg.get("year_usual_slots")
        if kind_cfg.get("year_usual_slots") is not None
        else DEFAULT_BDU_YEAR_USUAL_SLOTS
    )
    program_year_usual_slots = normalize_program_year_usual_slots(
        kind_cfg.get("program_year_usual_slots")
    )
    result = analyze_bdu_flat_exam_sheet(
        raw,
        term_sections=term_sections,
        term_rooms=term_rooms,
        default_duration=effective_duration,
        use_ethiopian_clock=bool(kind_cfg.get("use_ethiopian_clock", True)),
        expected_year=expected_year,
        exam_kind=kind,
        year_usual_slots=year_usual_slots,
        program_year_usual_slots=program_year_usual_slots,
        period_start=period_start,
        period_end=period_end,
    )

    draft_version_id: int | None = None
    if save_as_draft and result["exam_data"] is not None and result["placements"]:
        ver, _dropped = save_imported_exam_draft_version(
            db,
            term_id,
            result["exam_data"],
            result["placements"],
            result["violations"],
            exam_kind=kind,
            settings_snapshot=kind_cfg,
            created_by=user.id,
        )
        draft_version_id = ver.id
        log_audit(
            db,
            actor_id=user.id,
            action="exam_validate_sheet_draft",
            entity_type="timetable_version",
            entity_id=ver.id,
            details={
                "term_id": term_id,
                "exam_kind": kind,
                "filename": filename,
                "rows_parsed": result["rows_parsed"],
                "violations": len(result["violations"]),
                "issues": len(result["issues"]),
            },
        )
        db.commit()

    return {
        "term_id": term_id,
        "exam_kind": kind,
        "filename": filename,
        "ok": result["ok"],
        "rows_parsed": result["rows_parsed"],
        "schedule_year": result["schedule_year"],
        "exam_duration_minutes": result["exam_duration_minutes"],
        "counts": {
            "rows_parsed": result["rows_parsed"],
            "violations": len(result["violations"]),
            "errors": sum(1 for i in result["issues"] if i["severity"] == "error"),
            "warnings": sum(1 for i in result["issues"] if i["severity"] == "warning"),
            "unchecked_rows": len(result["unchecked_rows"]),
            "suggested_sections": len(result["suggested_sections"]),
            "suggested_rooms": len(result["suggested_rooms"]),
        },
        "violations": result["violations"],
        "issues": result["issues"],
        "unchecked_rows": result["unchecked_rows"],
        "excel_datetime_rows": result["excel_datetime_rows"],
        "room_capacity_checked": result["room_capacity_checked"],
        "room_capacity_note": result["room_capacity_note"],
        "suggested_sections": result["suggested_sections"],
        "suggested_rooms": result["suggested_rooms"],
        "draft_version_id": draft_version_id,
    }


@router.get("/terms/{term_id}/exams/setup")
def get_term_exams_setup(
    term_id: int,
    exam_kind: Literal["mid", "final"] = Query(default="mid"),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the saved exam setup (days, slots, invigilators, exams, policy) for ``exam_kind``."""
    term = _get_term_for_user(db, term_id, user)
    kind = normalize_exam_kind(exam_kind)
    kind_cfg = get_exam_kind_config(term, kind)
    saved_days = kind_cfg.get("exam_days")
    slots = list(
        db.scalars(
            select(TTExamSlot)
            .where(TTExamSlot.term_id == term_id, TTExamSlot.exam_kind == kind)
            .order_by(TTExamSlot.sort_order, TTExamSlot.id)
        )
    )
    invigs = list(
        db.scalars(
            select(TTExamInvigilator)
            .where(TTExamInvigilator.term_id == term_id, TTExamInvigilator.exam_kind == kind)
            .order_by(TTExamInvigilator.name)
        )
    )
    from sqlalchemy.orm import selectinload

    exams = list(
        db.scalars(
            select(TTExam)
            .options(selectinload(TTExam.sections), selectinload(TTExam.invigilators))
            .where(TTExam.term_id == term_id, TTExam.exam_kind == kind)
            .order_by(TTExam.id)
        )
    )
    has_setup = bool(saved_days is not None or slots or invigs or exams)
    exam_data_for_check = load_term_exam_data(db, term_id, exam_kind=kind, include_external=False)
    cross_year_groups = find_cross_year_common_groups(exam_data_for_check)
    term_programs = sorted(
        {
            (s.program or "").strip()
            for s in exam_data_for_check.sections.values()
            if (s.program or "").strip()
        }
    )

    return {
        "term_id": term_id,
        "exam_kind": kind,
        "has_setup": has_setup,
        "exam_days": list(saved_days) if saved_days is not None else [],
        "exam_duration_minutes": int(kind_cfg.get("exam_duration_minutes", 180 if kind == "final" else 90)),
        "min_rest_days": int(kind_cfg.get("min_rest_days", 1 if kind == "final" else 0)),
        "min_rest_days_hard": bool(kind_cfg.get("min_rest_days_hard", kind == "final")),
        "year_usual_slots": year_usual_slots_dict(
            normalize_year_usual_slots(
                kind_cfg.get("year_usual_slots")
                if kind_cfg.get("year_usual_slots") is not None
                else DEFAULT_BDU_YEAR_USUAL_SLOTS
            )
        ),
        "program_year_usual_slots": program_year_usual_slots_dict(
            normalize_program_year_usual_slots(kind_cfg.get("program_year_usual_slots"))
        ),
        "programs": term_programs,
        "cross_year_common_groups": cross_year_groups,
        "slots": [
            {
                "code": s.code,
                "label": s.label,
                "sort_order": s.sort_order,
                "start_minute": s.start_minute,
                "start_time": format_ethiopian_clock(s.start_minute)
                if s.start_minute is not None
                else None,
                "duration_minutes": s.duration_minutes,
                "is_exception_only": bool(s.is_exception_only),
            }
            for s in slots
        ],
        "invigilators": [
            {"name": i.name, "available_days": list(i.available_days or [])}
            for i in invigs
        ],
        "exams": [
            {
                "code": e.code,
                "course_code": e.course_code,
                "course_name": e.course_name,
                "section_codes": [s.code for s in e.sections],
                "common_group": e.common_group or "",
                "invigilators": [i.name for i in e.invigilators],
                "min_capacity": e.min_capacity,
                "allowed_slots": list(e.allowed_slot_codes or []),
                "fixed_day": e.fixed_day or None,
                "fixed_slot_code": e.fixed_slot_code or None,
                "rest_day_exception": bool(e.rest_day_exception),
                "rest_day_exception_reason": e.rest_day_exception_reason or "",
            }
            for e in exams
        ],
    }


@router.post("/terms/{term_id}/exams/setup")
def setup_term_exams(
    term_id: int,
    payload: ExamSetupRequest,
    exam_kind: Literal["mid", "final"] | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = _get_term_for_user(db, term_id, user)
    kind = normalize_exam_kind(exam_kind or payload.exam_kind or "mid")

    # Validate Ethiopian calendar date strings (keeping legacy 'Day N' labels backward-compatible)
    for raw_day in payload.exam_days:
        txt = raw_day.strip()
        if any(ch in txt for ch in ("/", "-")) and any(ch.isdigit() for ch in txt):
            try:
                ed = parse_ethiopian_date(txt)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
            if ethiopian_weekday(ed) == "Sunday":
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=(
                        f"Exam day '{txt}' falls on a Sunday; "
                        "Sunday exams are not allowed (Saturday is allowed)."
                    ),
                )

    cfg_updates: dict[str, Any] = {"exam_days": list(payload.exam_days)}
    if payload.exam_duration_minutes is not None:
        cfg_updates["exam_duration_minutes"] = int(payload.exam_duration_minutes)
    if payload.min_rest_days is not None:
        cfg_updates["min_rest_days"] = int(payload.min_rest_days)
    if payload.min_rest_days_hard is not None:
        cfg_updates["min_rest_days_hard"] = bool(payload.min_rest_days_hard)
    if payload.year_usual_slots is not None:
        cfg_updates["year_usual_slots"] = year_usual_slots_dict(
            normalize_year_usual_slots(payload.year_usual_slots)
        )
    if payload.program_year_usual_slots is not None:
        cfg_updates["program_year_usual_slots"] = program_year_usual_slots_dict(
            normalize_program_year_usual_slots(payload.program_year_usual_slots)
        )
    updated_cfg = update_exam_kind_config(term, kind, cfg_updates)
    use_eth_clock = bool(updated_cfg.get("use_ethiopian_clock", True))

    warnings: list[str] = []

    existing_slots = {
        normalize_key(s.code): s
        for s in db.scalars(
            select(TTExamSlot).where(TTExamSlot.term_id == term_id, TTExamSlot.exam_kind == kind)
        )
    }
    submitted_slot_keys: set[str] = set()
    for idx, slot in enumerate(payload.slots):
        k = normalize_key(slot.code)
        submitted_slot_keys.add(k)
        order_val = slot.sort_order if slot.sort_order is not None else idx
        start_min = slot.start_minute
        if start_min is None and slot.start_time and slot.start_time.strip():
            try:
                start_min = (
                    parse_ethiopian_clock(slot.start_time)
                    if use_eth_clock
                    else parse_western_clock(slot.start_time)
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Slot '{slot.code}': {exc}",
                ) from exc
        is_exc = (
            bool(slot.is_exception_only)
            if slot.is_exception_only is not None
            else (start_min == EXCEPTION_ONLY_START_MINUTE)
        )
        obj = existing_slots.get(k)
        if obj is None:
            obj = TTExamSlot(
                term_id=term_id,
                exam_kind=kind,
                code=slot.code,
                label=slot.label,
                sort_order=order_val,
                start_minute=start_min,
                duration_minutes=slot.duration_minutes,
                is_exception_only=is_exc,
            )
            db.add(obj)
            existing_slots[k] = obj
        else:
            obj.label = slot.label
            obj.sort_order = order_val
            obj.start_minute = start_min
            obj.duration_minutes = slot.duration_minutes
            obj.is_exception_only = is_exc

    existing_invigs = {
        normalize_key(i.name): i
        for i in db.scalars(
            select(TTExamInvigilator).where(
                TTExamInvigilator.term_id == term_id,
                TTExamInvigilator.exam_kind == kind,
            )
        )
    }
    submitted_invig_keys: set[str] = set()
    for inv in payload.invigilators:
        k = normalize_key(inv.name)
        submitted_invig_keys.add(k)
        obj = existing_invigs.get(k)
        campus_lec = get_or_create_campus_lecturer_exact(db, name=inv.name)
        if obj is None:
            obj = TTExamInvigilator(
                term_id=term_id,
                exam_kind=kind,
                name=inv.name,
                available_days=list(inv.available_days),
                campus_lecturer_id=campus_lec.id,
            )
            db.add(obj)
            existing_invigs[k] = obj
        else:
            obj.available_days = list(inv.available_days)
            if obj.campus_lecturer_id is None:
                obj.campus_lecturer_id = campus_lec.id
    db.flush()

    sections_by_code = {
        normalize_key(s.code): s
        for s in db.scalars(select(TTSection).where(TTSection.term_id == term_id))
    }
    existing_exams = {
        normalize_key(e.code): e
        for e in db.scalars(
            select(TTExam).where(TTExam.term_id == term_id, TTExam.exam_kind == kind)
        )
    }
    submitted_exam_keys: set[str] = set()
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
        allowed_codes = [c.strip() for c in item.allowed_slots if c.strip()]
        for ac in allowed_codes:
            if normalize_key(ac) not in existing_slots:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unknown allowed slot '{ac}' on exam '{item.code}'.",
                )
        fixed_day_val = (item.fixed_day or "").strip() or None
        if fixed_day_val is not None:
            in_normal = any(same_exam_day(fixed_day_val, d) for d in payload.exam_days)
            if not in_normal and not is_early_exam_date(fixed_day_val, tuple(payload.exam_days)):
                ed_pin = try_parse_ethiopian_date(fixed_day_val)
                if ed_pin is not None and ethiopian_weekday(ed_pin) == "Sunday":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Fixed day '{fixed_day_val}' on exam '{item.code}' falls on Sunday. Sunday exams are not allowed.",
                    )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Fixed day '{fixed_day_val}' on exam '{item.code}' must be in exam_days "
                        "or a valid non-Sunday Ethiopian date before the normal exam period."
                    ),
                )
        fixed_slot_val = (item.fixed_slot_code or "").strip() or None
        if fixed_slot_val is not None:
            if normalize_key(fixed_slot_val) not in existing_slots:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unknown fixed slot '{fixed_slot_val}' on exam '{item.code}'.",
                )
        k = normalize_key(item.code)
        submitted_exam_keys.add(k)
        obj = existing_exams.get(k)
        if obj is None:
            obj = TTExam(
                term_id=term_id,
                exam_kind=kind,
                code=item.code,
                course_code=item.course_code,
                course_name=item.course_name,
                common_group=item.common_group,
                min_capacity=item.min_capacity,
                allowed_slot_codes=allowed_codes or None,
                fixed_day=fixed_day_val,
                fixed_slot_code=fixed_slot_val,
                rest_day_exception=bool(item.rest_day_exception),
                rest_day_exception_reason=item.rest_day_exception_reason.strip(),
            )
            obj.sections = sec_objs
            obj.invigilators = inv_objs
            db.add(obj)
        else:
            obj.course_code = item.course_code
            obj.course_name = item.course_name
            obj.common_group = item.common_group
            obj.min_capacity = item.min_capacity
            obj.allowed_slot_codes = allowed_codes or None
            obj.fixed_day = fixed_day_val
            obj.fixed_slot_code = fixed_slot_val
            obj.rest_day_exception = bool(item.rest_day_exception)
            obj.rest_day_exception_reason = item.rest_day_exception_reason.strip()
            obj.sections = sec_objs
            obj.invigilators = inv_objs
    db.flush()

    # Sync removals without violating FK constraints from saved exam versions of this kind.
    referenced_exam_ids = set(
        db.scalars(
            select(TTExamPlacement.exam_id)
            .join(TTVersion, TTExamPlacement.version_id == TTVersion.id)
            .where(TTVersion.term_id == term_id, TTVersion.exam_kind == kind)
        )
    )
    referenced_slot_ids = set(
        db.scalars(
            select(TTExamPlacement.slot_id)
            .join(TTVersion, TTExamPlacement.version_id == TTVersion.id)
            .where(TTVersion.term_id == term_id, TTVersion.exam_kind == kind)
        )
    )

    removed_exams = 0
    kept_exam_invig_ids: set[int] = set()
    for k, ex_obj in list(existing_exams.items()):
        if k in submitted_exam_keys:
            continue
        if ex_obj.id in referenced_exam_ids:
            warnings.append(
                f"Exam '{ex_obj.code}' was kept because an existing exam version references it."
            )
            for linked_inv in ex_obj.invigilators:
                kept_exam_invig_ids.add(linked_inv.id)
        else:
            db.delete(ex_obj)
            removed_exams += 1

    removed_invigs = 0
    for k, inv_obj in list(existing_invigs.items()):
        if k in submitted_invig_keys:
            continue
        if inv_obj.id in kept_exam_invig_ids:
            warnings.append(
                f"Invigilator '{inv_obj.name}' was kept because a referenced exam still links to them."
            )
        else:
            db.delete(inv_obj)
            removed_invigs += 1

    removed_slots = 0
    for k, slot_obj in list(existing_slots.items()):
        if k in submitted_slot_keys:
            continue
        if slot_obj.id in referenced_slot_ids:
            warnings.append(
                f"Slot '{slot_obj.code}' was kept because an existing exam version references it."
            )
        else:
            db.delete(slot_obj)
            removed_slots += 1

    log_audit(
        db,
        actor_id=user.id,
        action="exam_setup_update",
        entity_type="timetable_term",
        entity_id=term_id,
        details={
            "exam_kind": kind,
            "exam_days": len(payload.exam_days),
            "slots": len(payload.slots),
            "invigilators": len(payload.invigilators),
            "exams": len(payload.exams),
            "removed": {
                "exams": removed_exams,
                "slots": removed_slots,
                "invigilators": removed_invigs,
            },
            "warnings": warnings,
        },
    )
    db.commit()
    return {
        "term_id": term_id,
        "exam_kind": kind,
        "exams": len(payload.exams),
        "slots": len(payload.slots),
        "warnings": warnings,
    }


@router.post("/terms/{term_id}/exams/common-group-time")
def set_common_group_exam_time(
    term_id: int,
    payload: CommonGroupTimeRequest,
    exam_kind: Literal["mid", "final"] | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Assign one officer-chosen exam time slot to every exam in a cross-year common group."""
    _get_term_for_user(db, term_id, user)
    kind = normalize_exam_kind(exam_kind or payload.exam_kind or "mid")
    target_slot_k = normalize_key(payload.slot_code)
    slot = next(
        (
            s
            for s in db.scalars(
                select(TTExamSlot).where(
                    TTExamSlot.term_id == term_id, TTExamSlot.exam_kind == kind
                )
            )
            if normalize_key(s.code) == target_slot_k
        ),
        None,
    )
    if slot is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown exam slot '{payload.slot_code}' for {kind} exams.",
        )

    target_cg_k = normalize_key(payload.common_group)
    exams = [
        e
        for e in db.scalars(
            select(TTExam).where(TTExam.term_id == term_id, TTExam.exam_kind == kind)
        )
        if normalize_key(e.common_group or "") == target_cg_k
    ]
    if not exams:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No {kind} exams found in common group '{payload.common_group}'.",
        )
    for ex in exams:
        ex.allowed_slot_codes = [slot.code]
    log_audit(
        db,
        actor_id=user.id,
        action="exam_common_group_time",
        entity_type="timetable_term",
        entity_id=term_id,
        details={
            "exam_kind": kind,
            "common_group": payload.common_group,
            "slot_code": slot.code,
            "updated_exams": len(exams),
        },
    )
    db.commit()
    return {
        "term_id": term_id,
        "exam_kind": kind,
        "common_group": payload.common_group,
        "slot_code": slot.code,
        "updated_exams": len(exams),
    }


@router.post("/terms/{term_id}/exams/generate", status_code=status.HTTP_202_ACCEPTED)
def start_exam_generation(
    term_id: int,
    payload: GenerateRequest | None = None,
    exam_kind: Literal["mid", "final"] | None = Query(default=None),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    term = _get_term_for_user(db, term_id, user)
    req = payload or GenerateRequest()
    kind = normalize_exam_kind(exam_kind or req.exam_kind or "mid")
    limit = int(req.time_limit_seconds or 60)
    seed = req.random_seed if req.random_seed is not None else draw_seed()
    kind_cfg = get_exam_kind_config(term, kind)

    job = TTGenerationJob(
        term_id=term_id,
        schedule_type="exam",
        exam_kind=kind,
        status="queued",
        time_limit_seconds=limit,
        seed=seed,
        settings_snapshot=dict(kind_cfg),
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
        details={"term_id": term_id, "exam_kind": kind, "seed": seed},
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
        target=_run_exam_solve_job,
        args=(factory, job.id, term_id, kind, limit, seed, user.id, cancel_event),
        name=f"tt-exam-solve-{job.id}",
        daemon=True,
    )
    worker.start()
    return {"job_id": job.id, "exam_kind": kind, "status": job.status, "seed": job.seed}


@router.get("/versions/{version_id}/export/exam-pdf")
def export_exam_version_pdf(
    version_id: int,
    layout: Literal["full", "bdu", "master", "sections"] = Query(default="full"),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> Response:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "exam":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam version not found.")
    _get_term_for_user(db, version.term_id, user)
    stored_violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if stored_violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Export refused: exam version has {len(stored_violations)} stored violation(s).",
        )
    data = load_exam_version_data(db, version)
    placements = load_exam_version_placements(db, version.id)
    is_draft = version.status != "published"
    kind = normalize_exam_kind(version.exam_kind or data.settings.exam_kind or "mid")
    try:
        blob = export_exam_pdf(
            data,
            placements,
            version=version.version_number,
            is_draft=is_draft,
            layout=layout,
            faculty_name=_get_faculty_name(db, version.term_id),
        )
    except ExportRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="exam_export",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"format": "pdf", "exam_kind": kind, "layout": layout, "is_draft": is_draft},
    )
    db.commit()
    suffix = "" if layout == "full" else f"_{layout}"
    prefix = "final_exam_schedule" if kind == "final" else "mid_exam_schedule"
    return Response(
        content=blob,
        media_type=PDF_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{prefix}_v{version.version_number}{suffix}.pdf"'
        },
    )


@router.get("/versions/{version_id}/export/exam-excel")
def export_exam_version_excel(
    version_id: int,
    layout: Literal["master", "bdu"] = Query(default="master"),
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> Response:
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "exam":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam version not found.")
    _get_term_for_user(db, version.term_id, user)
    stored_violations = list(
        db.scalars(select(TTViolation).where(TTViolation.version_id == version.id))
    )
    if stored_violations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Export refused: exam version has {len(stored_violations)} stored violation(s).",
        )
    data = load_exam_version_data(db, version)
    placements = load_exam_version_placements(db, version.id)
    kind = normalize_exam_kind(version.exam_kind or data.settings.exam_kind or "mid")
    try:
        blob = export_exam_excel(
            data,
            placements,
            version=version.version_number,
            layout=layout,
            faculty_name=_get_faculty_name(db, version.term_id),
        )
    except ExportRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    log_audit(
        db,
        actor_id=user.id,
        action="exam_export",
        entity_type="timetable_version",
        entity_id=version.id,
        details={"format": "excel", "exam_kind": kind, "layout": layout},
    )
    db.commit()
    suffix = "" if layout == "master" else f"_{layout}"
    prefix = "final_exam_schedule" if kind == "final" else "mid_exam_schedule"
    return Response(
        content=blob,
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{prefix}_v{version.version_number}{suffix}.xlsx"'
        },
    )


# ------------------------------------------------------------------ exam manual move / swap


def _persist_exam_placements(
    db: Session,
    version: TTVersion,
    placements: tuple[Any, ...],
    *,
    updated_data: Any | None = None,
) -> None:
    """Persist validated zero-violation exam placements onto a draft exam version."""
    kind = normalize_exam_kind(version.exam_kind or "mid")
    existing_rows = list(
        db.scalars(select(TTExamPlacement).where(TTExamPlacement.version_id == version.id))
    )
    if existing_rows:
        exams_by_key = {
            normalize_key(e.code): e
            for e in db.scalars(
                select(TTExam).where(TTExam.term_id == version.term_id, TTExam.exam_kind == kind)
            )
        }
        slots_by_key = {
            normalize_key(s.code): s
            for s in db.scalars(
                select(TTExamSlot).where(
                    TTExamSlot.term_id == version.term_id, TTExamSlot.exam_kind == kind
                )
            )
        }
        rooms_by_key = {
            normalize_key(r.code): r
            for r in db.scalars(select(TTRoom).where(TTRoom.term_id == version.term_id))
        }
        rows_by_exam_id = {r.exam_id: r for r in existing_rows}
        for p in placements:
            ex = exams_by_key.get(normalize_key(p.exam_code))
            sl = slots_by_key.get(normalize_key(p.slot_code))
            rm = rooms_by_key.get(normalize_key(p.room_code))
            if ex is None or sl is None or rm is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Exam placement references missing term entity ({p.exam_code}, {p.slot_code}, {p.room_code}).",
                )
            row = rows_by_exam_id.get(ex.id)
            if row is not None:
                row.day_label = p.day
                row.slot_id = sl.id
                row.room_id = rm.id
            else:
                db.add(
                    TTExamPlacement(
                        version_id=version.id,
                        exam_id=ex.id,
                        day_label=p.day,
                        slot_id=sl.id,
                        room_id=rm.id,
                    )
                )
    else:
        metrics = dict(version.metrics_json or {})
        metrics["imported_placements"] = [
            {
                "exam_code": p.exam_code,
                "day": p.day,
                "slot_code": p.slot_code,
                "room_code": p.room_code,
            }
            for p in placements
        ]
        version.metrics_json = metrics

    if updated_data is not None:
        version.exam_snapshot_json = serialize_exam_import_data(updated_data)

    db.execute(delete(TTViolation).where(TTViolation.version_id == version.id))
    version.manually_edited = True
    bump_version_revision(version)


@router.post("/versions/{version_id}/exams/move")
def manual_move_exam(
    version_id: int,
    payload: ExamMoveRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Move one exam (and optionally its common-course partners) on a draft exam version."""
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "exam":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam version not found.")
    _get_term_for_user(db, version.term_id, user)
    if version.status == "published":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot edit a published exam schedule. Unpublish this version first.",
        )

    exam_data = load_exam_version_data(db, version)
    current = load_exam_version_placements(db, version.id)
    try:
        adjusted = move_exam(
            exam_data,
            current,
            payload.exam_code,
            payload.target_day,
            payload.target_slot_code,
            payload.target_room_code,
            move_common_group=payload.move_common_group,
            allow_rest_day_exception=payload.allow_rest_day_exception,
            allow_time_exception=payload.allow_time_exception,
            exception_reason=payload.exception_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    effective_data = adjusted.updated_data or exam_data
    if not adjusted.ok:
        first_label = rule_label(adjusted.violation_kinds[0]) if adjusted.violation_kinds else "Constraint violation"
        return {
            "ok": False,
            "version_id": version.id,
            "display_message": f"Move rejected: {first_label}. Stored exam schedule unchanged.",
            "violation_kinds": list(adjusted.violation_kinds),
            "violations": [
                format_violation(v.kind, v.message, effective_data, schedule_type="exam")
                for v in adjusted.report.violations
            ],
        }

    _persist_exam_placements(
        db, version, adjusted.placements, updated_data=adjusted.updated_data
    )
    msg = format_exam_move_success(
        effective_data,
        payload.exam_code,
        payload.target_day,
        payload.target_slot_code,
        payload.target_room_code,
        move_common_group=payload.move_common_group,
    )
    log_audit(
        db,
        actor_id=user.id,
        action="exam_manual_edit",
        entity_type="timetable_version",
        entity_id=version.id,
        details={
            "op": "move",
            "exam_kind": version.exam_kind or "mid",
            "exam_code": payload.exam_code,
            "target_day": payload.target_day,
            "target_slot_code": payload.target_slot_code,
            "target_room_code": payload.target_room_code,
            "move_common_group": payload.move_common_group,
            "allow_rest_day_exception": payload.allow_rest_day_exception,
            "allow_time_exception": payload.allow_time_exception,
            "exception_reason": payload.exception_reason,
            "violations": 0,
        },
    )
    db.commit()
    return {
        "ok": True,
        "version_id": version.id,
        "display_message": msg,
        "violation_kinds": [],
        "violations": [],
    }


@router.post("/versions/{version_id}/exams/swap")
def manual_swap_exams(
    version_id: int,
    payload: ExamSwapRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Swap day, shift, and room between two exams on a draft exam version."""
    version = db.get(TTVersion, version_id)
    if version is None or version.schedule_type != "exam":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam version not found.")
    _get_term_for_user(db, version.term_id, user)
    if version.status == "published":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot edit a published exam schedule. Unpublish this version first.",
        )

    exam_data = load_exam_version_data(db, version)
    current = load_exam_version_placements(db, version.id)
    try:
        adjusted = swap_exams(
            exam_data,
            current,
            payload.exam_code_a,
            payload.exam_code_b,
            allow_rest_day_exception=payload.allow_rest_day_exception,
            allow_time_exception=payload.allow_time_exception,
            exception_reason=payload.exception_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    effective_data = adjusted.updated_data or exam_data
    if not adjusted.ok:
        first_label = rule_label(adjusted.violation_kinds[0]) if adjusted.violation_kinds else "Constraint violation"
        return {
            "ok": False,
            "version_id": version.id,
            "display_message": f"Swap rejected: {first_label}. Stored exam schedule unchanged.",
            "violation_kinds": list(adjusted.violation_kinds),
            "violations": [
                format_violation(v.kind, v.message, effective_data, schedule_type="exam")
                for v in adjusted.report.violations
            ],
        }

    _persist_exam_placements(
        db, version, adjusted.placements, updated_data=adjusted.updated_data
    )
    msg = format_exam_swap_success(effective_data, payload.exam_code_a, payload.exam_code_b)
    log_audit(
        db,
        actor_id=user.id,
        action="exam_manual_edit",
        entity_type="timetable_version",
        entity_id=version.id,
        details={
            "op": "swap",
            "exam_kind": version.exam_kind or "mid",
            "exam_code_a": payload.exam_code_a,
            "exam_code_b": payload.exam_code_b,
            "allow_rest_day_exception": payload.allow_rest_day_exception,
            "allow_time_exception": payload.allow_time_exception,
            "exception_reason": payload.exception_reason,
            "violations": 0,
        },
    )
    db.commit()
    return {
        "ok": True,
        "version_id": version.id,
        "display_message": msg,
        "violation_kinds": [],
        "violations": [],
    }


# ------------------------------------------------------------------ term rooms management


def _serialize_room(
    room: TTRoom,
    *,
    duplicate_names: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    eff_types: list[str] = []
    seen: set[str] = set()
    for raw_t in (room.room_type, *(room.room_types or ())):
        val = str(raw_t or "").strip()
        if val and val.casefold() not in seen:
            seen.add(val.casefold())
            eff_types.append(val)
    return {
        "id": room.id,
        "code": room.code,
        "canonical_code": canonical_room_code(room.code),
        "campus_room_id": room.campus_room_id,
        "building": room.building,
        "capacity": room.capacity,
        "room_type": room.room_type,
        "room_types": eff_types,
        "display_name": room.display_name,
        "room_display": format_room_display(room.code, room.display_name, duplicate_names),
    }


@router.get("/terms/{term_id}/rooms")
def list_term_rooms(
    term_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List all rooms registered on a term ordered by code."""
    _get_term_for_user(db, term_id, user)
    rooms = list(
        db.scalars(select(TTRoom).where(TTRoom.term_id == term_id).order_by(TTRoom.code))
    )
    dups = duplicate_room_display_names(rooms)
    return [_serialize_room(r, duplicate_names=dups) for r in rooms]


@router.post("/terms/{term_id}/rooms")
def upsert_term_room(
    term_id: int,
    payload: TermRoomUpsertRequest,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create or update a room on a term (matched by normalized room code)."""
    _get_term_for_user(db, term_id, user)
    clean_code = " ".join(payload.code.strip().split())
    if not clean_code:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Room code cannot be blank.",
        )
    target_key = normalize_key(clean_code)
    existing_rooms = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term_id)))
    room = next((r for r in existing_rooms if normalize_key(r.code) == target_key), None)
    clean_type = payload.room_type.strip() or "lecture_hall"
    eff_room_types: list[str] = []
    seen_rt: set[str] = set()
    for raw_t in (clean_type, *(payload.room_types or ())):
        val = str(raw_t or "").strip()
        if val and val.casefold() not in seen_rt:
            seen_rt.add(val.casefold())
            eff_room_types.append(val)
    is_lab = any("lab" in rt.casefold() for rt in eff_room_types)
    campus_room = get_or_create_campus_room(
        db,
        code=clean_code,
        display_name=payload.display_name.strip(),
        building=payload.building.strip(),
        capacity=payload.capacity,
        room_type=clean_type,
        room_types=eff_room_types,
    )
    if room is None:
        room = TTRoom(
            term_id=term_id,
            code=clean_code,
            building=payload.building.strip(),
            capacity=payload.capacity,
            room_type=clean_type,
            room_types=eff_room_types,
            display_name=payload.display_name.strip(),
            is_lab=is_lab,
            campus_room_id=campus_room.id,
        )
        db.add(room)
        db.flush()
    else:
        room.building = payload.building.strip()
        room.capacity = payload.capacity
        room.room_type = clean_type
        room.room_types = eff_room_types
        room.display_name = payload.display_name.strip()
        room.is_lab = is_lab
        room.campus_room_id = campus_room.id
        db.flush()

    log_audit(
        db,
        actor_id=user.id,
        action="room_upsert",
        entity_type="timetable_room",
        entity_id=room.id,
        details={
            "term_id": term_id,
            "code": room.code,
            "capacity": room.capacity,
            "room_type": room.room_type,
        },
    )
    db.commit()
    db.refresh(room)
    _invalidate_bind_cache(db)
    all_rooms = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term_id)))
    dups = duplicate_room_display_names(all_rooms)
    return _serialize_room(room, duplicate_names=dups)


@router.delete("/terms/{term_id}/rooms/{room_id}")
def delete_term_room(
    term_id: int,
    room_id: int,
    user: CurrentUser = Depends(_officer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a room from a term unless referenced by any class or exam placement."""
    _get_term_for_user(db, term_id, user)
    room = db.scalar(select(TTRoom).where(TTRoom.id == room_id, TTRoom.term_id == term_id))
    if room is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found.")

    exam_refs = int(
        db.scalar(select(func.count(TTExamPlacement.id)).where(TTExamPlacement.room_id == room.id))
        or 0
    )
    class_refs = int(
        db.scalar(select(func.count(TTPlacedSession.id)).where(TTPlacedSession.room_id == room.id))
        or 0
    )
    if exam_refs > 0 or class_refs > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot delete room '{room.code}': referenced by "
                f"{exam_refs} exam placement(s) and {class_refs} class placement(s)."
            ),
        )

    code = room.code
    db.delete(room)
    log_audit(
        db,
        actor_id=user.id,
        action="room_delete",
        entity_type="timetable_room",
        entity_id=room_id,
        details={"term_id": term_id, "code": code},
    )
    db.commit()
    _invalidate_bind_cache(db)
    return {"deleted": True, "room_id": room_id}

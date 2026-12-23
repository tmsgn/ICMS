"""Repository translating between PostgreSQL/SQLite tt_* models and pure engine dataclasses."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from .engine.exam import (
    ExamImportData,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    ExamSolveResult,
)
from .engine.keys import normalize_key
from .engine.models import (
    Course,
    ImportData,
    Placement,
    Room,
    Section,
    Session as EngineSession,
    Settings as EngineSettings,
    Teacher,
    TimeBlock,
)
from .engine.solver import SolveResult
from .engine.validator import ValidationReport
from .engine.versions import MAX_KEPT_VERSIONS, VersionCandidate, select_version_to_drop
from .models import (
    TTCourse,
    TTDepartment,
    TTExam,
    TTExamInvigilator,
    TTExamPlacement,
    TTExamSlot,
    TTGenerationJob,
    TTManualEdit,
    TTOffering,
    TTPlacedSession,
    TTRoom,
    TTSection,
    TTTeacher,
    TTTerm,
    TTTimeBlock,
    TTVersion,
    TTViolation,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_or_create_department(
    db: Session,
    name: str,
    *,
    code: str | None = None,
    faculty_id: int | None = None,
) -> TTDepartment:
    clean_name = name.strip() or "General"
    clean_code = (code or normalize_key(clean_name).replace(" ", "_").upper())[:64]
    stmt = select(TTDepartment).where(TTDepartment.code == clean_code)
    if faculty_id is not None:
        stmt = stmt.where(TTDepartment.faculty_id == faculty_id)
    else:
        stmt = stmt.where(TTDepartment.faculty_id.is_(None))
    existing = db.scalar(stmt)
    if existing is not None:
        return existing
    dept = TTDepartment(faculty_id=faculty_id, code=clean_code, name=clean_name)
    db.add(dept)
    db.flush()
    return dept


def load_term_import_data(
    db: Session, term_id: int, *, settings_override: dict[str, Any] | None = None
) -> ImportData:
    """Load one term's full master data into the pure engine's ``ImportData``."""
    term = db.get(TTTerm, term_id)
    if term is None:
        raise LookupError(f"Term {term_id} not found.")

    cfg = {**(term.default_settings or {}), **(settings_override or {})}
    working_days = tuple(int(d) for d in (cfg.get("working_days") or term.working_days or [1, 2, 3, 4, 5]))
    settings = EngineSettings(
        title=str(cfg.get("title") or term.name),
        working_days=working_days,
        solver_time_limit_seconds=int(cfg.get("solver_time_limit_seconds", 120)),
        ethiopian_time_labels=bool(cfg.get("ethiopian_time_labels", False)),
        band_mode=bool(cfg.get("band_mode", False)),
        w_gap=int(cfg.get("w_gap", 10)),
        w_day_length=int(cfg.get("w_day_length", 1)),
        w_home_room=int(cfg.get("w_home_room", 120)),
        w_afternoon=int(cfg.get("w_afternoon", 20)),
        w_start=int(cfg.get("w_start", 8)),
        one_lab_per_half_day=bool(cfg.get("one_lab_per_half_day", True)),
        random_seed=int(cfg["random_seed"]) if cfg.get("random_seed") is not None else None,
        w_extra_room=int(cfg.get("w_extra_room", 80)),
        w_room_switch=int(cfg.get("w_room_switch", 60)),
    )

    tb_rows = list(
        db.scalars(
            select(TTTimeBlock)
            .where(TTTimeBlock.term_id == term_id)
            .order_by(TTTimeBlock.sort_order, TTTimeBlock.start_minute)
        )
    )
    time_blocks = tuple(
        TimeBlock(
            code=tb.code,
            start=tb.start_minute,
            end=tb.end_minute,
            kind=tb.kind,
            row=idx,
            band=tb.band,
            label=tb.label,
        )
        for idx, tb in enumerate(tb_rows, start=2)
    )

    teacher_rows = list(db.scalars(select(TTTeacher).where(TTTeacher.term_id == term_id)))
    teachers = {
        normalize_key(t.name): Teacher(
            name=t.name,
            title=t.title,
            available_days=tuple(int(d) for d in t.available_days) if t.available_days else working_days,
            available_from=t.available_from_minute,
            available_to=t.available_to_minute,
            max_minutes_per_day=t.max_minutes_per_day,
            max_minutes_per_week=t.max_minutes_per_week,
            row=idx,
        )
        for idx, t in enumerate(teacher_rows, start=2)
    }

    room_rows = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term_id)))
    rooms_by_id = {r.id: r for r in room_rows}
    rooms = {
        normalize_key(r.code): Room(
            code=r.code,
            building=r.building,
            capacity=r.capacity,
            room_type=r.room_type,
            features=tuple(r.features or ()),
            row=idx,
            display_name=r.display_name,
        )
        for idx, r in enumerate(room_rows, start=2)
    }

    section_rows = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == term_id)
        )
    )
    sections = {
        normalize_key(s.code): Section(
            code=s.code,
            program=s.program,
            department=s.department.name if s.department else "",
            year=s.year,
            enrollment=s.enrollment,
            group1_enrollment=s.group1_enrollment,
            group2_enrollment=s.group2_enrollment,
            row=idx,
            display_name=s.display_name,
            home_room=rooms_by_id[s.home_room_id].code if s.home_room_id in rooms_by_id else "",
        )
        for idx, s in enumerate(section_rows, start=2)
    }

    course_rows = list(db.scalars(select(TTCourse).where(TTCourse.term_id == term_id)))
    courses = {
        normalize_key(c.code): Course(
            code=c.code,
            name=c.name,
            credits=c.credits,
            row=idx,
        )
        for idx, c in enumerate(course_rows, start=2)
    }

    offering_rows = list(
        db.scalars(
            select(TTOffering)
            .options(
                selectinload(TTOffering.course),
                selectinload(TTOffering.sections),
                selectinload(TTOffering.teachers),
            )
            .where(TTOffering.term_id == term_id)
            .order_by(TTOffering.id)
        )
    )
    sessions = tuple(
        EngineSession(
            code=o.code,
            course_code=o.course.code if o.course else "",
            name=o.name,
            session_type=o.session_type,
            weekly_frequency=o.weekly_frequency,
            consecutive_periods=o.consecutive_periods,
            scope=o.scope,
            section_codes=tuple(s.code for s in o.sections),
            group=o.group_code,
            teachers=tuple(t.name for t in o.teachers),
            min_capacity=o.min_capacity,
            required_room_type=o.required_room_type,
            required_features=tuple(o.required_features or ()),
            row=idx,
            pair_key=o.pair_key or "",
        )
        for idx, o in enumerate(offering_rows, start=2)
    )

    return ImportData(
        settings=settings,
        time_blocks=time_blocks,
        teachers=teachers,
        rooms=rooms,
        sections=sections,
        courses=courses,
        sessions=sessions,
    )


def load_term_exam_data(
    db: Session, term_id: int, *, exam_days: tuple[str, ...] | None = None
) -> ExamImportData:
    """Load one term's exam entities into the pure exam engine's ``ExamImportData``."""
    term = db.get(TTTerm, term_id)
    if term is None:
        raise LookupError(f"Term {term_id} not found.")

    cfg = term.default_settings or {}
    days = exam_days or tuple(cfg.get("exam_days") or ("Day 1", "Day 2", "Day 3", "Day 4", "Day 5"))
    settings = ExamSettings(
        title=f"{term.name} - Examination Schedule",
        exam_days=days,
        solver_time_limit_seconds=int(cfg.get("exam_solver_time_limit_seconds", 60)),
        random_seed=int(cfg["random_seed"]) if cfg.get("random_seed") is not None else None,
        exam_duration_minutes=int(cfg.get("exam_duration_minutes", 90)),
        w_exam_room_stability=int(cfg.get("w_exam_room_stability", 30)),
        min_rest_days=int(cfg.get("min_rest_days", 0)),
        min_rest_days_hard=bool(cfg.get("min_rest_days_hard", False)),
        seating_ratio=float(cfg.get("seating_ratio", 1.0)),
        use_ethiopian_clock=bool(cfg.get("use_ethiopian_clock", True)),
        semester=term.semester or "",
    )

    slot_rows = list(
        db.scalars(
            select(TTExamSlot)
            .where(TTExamSlot.term_id == term_id)
            .order_by(TTExamSlot.sort_order, TTExamSlot.id)
        )
    )
    slots = tuple(
        ExamSlot(
            code=s.code,
            label=s.label,
            order=s.sort_order,
            row=idx,
            start_minute=s.start_minute,
            duration_minutes=s.duration_minutes,
        )
        for idx, s in enumerate(slot_rows, start=2)
    )

    room_rows = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term_id)))
    rooms = {
        normalize_key(r.code): ExamRoom(code=r.code, building=r.building, capacity=r.capacity, row=idx)
        for idx, r in enumerate(room_rows, start=2)
    }

    section_rows = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == term_id)
        )
    )
    sections = {
        normalize_key(s.code): ExamSection(
            code=s.code,
            program=s.program,
            year=s.year,
            enrollment=s.enrollment,
            display_name=s.display_name or s.code,
            row=idx,
            department=(s.department.name if s.department else s.program),
        )
        for idx, s in enumerate(section_rows, start=2)
    }

    invig_rows = list(db.scalars(select(TTExamInvigilator).where(TTExamInvigilator.term_id == term_id)))
    invigilators = {
        normalize_key(i.name): ExamInvigilator(
            name=i.name,
            available_days=tuple(i.available_days or ()),
            row=idx,
        )
        for idx, i in enumerate(invig_rows, start=2)
    }

    exam_rows = list(
        db.scalars(
            select(TTExam)
            .options(selectinload(TTExam.sections), selectinload(TTExam.invigilators))
            .where(TTExam.term_id == term_id)
            .order_by(TTExam.id)
        )
    )
    exams = tuple(
        ExamItem(
            code=e.code,
            course_code=e.course_code,
            course_name=e.course_name,
            section_codes=tuple(s.code for s in e.sections),
            common_group=e.common_group or "",
            invigilators=tuple(i.name for i in e.invigilators),
            min_capacity=e.min_capacity,
            row=idx,
            allowed_slot_codes=tuple(str(c) for c in (e.allowed_slot_codes or ())),
            fixed_day=e.fixed_day or "",
            fixed_slot_code=e.fixed_slot_code or "",
        )
        for idx, e in enumerate(exam_rows, start=2)
    )

    return ExamImportData(
        settings=settings,
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators=invigilators,
        exams=exams,
    )


def serialize_exam_import_data(data: ExamImportData) -> dict[str, Any]:
    """Serialize an ``ExamImportData`` bundle into a JSON-safe snapshot dict."""
    return {
        "settings": {
            "title": data.settings.title,
            "exam_days": list(data.settings.exam_days),
            "solver_time_limit_seconds": data.settings.solver_time_limit_seconds,
            "random_seed": data.settings.random_seed,
            "exam_duration_minutes": data.settings.exam_duration_minutes,
            "w_exam_room_stability": data.settings.w_exam_room_stability,
            "min_rest_days": data.settings.min_rest_days,
            "min_rest_days_hard": data.settings.min_rest_days_hard,
            "seating_ratio": data.settings.seating_ratio,
            "use_ethiopian_clock": data.settings.use_ethiopian_clock,
            "semester": data.settings.semester,
        },
        "slots": [
            {
                "code": s.code,
                "label": s.label,
                "order": s.order,
                "row": s.row,
                "start_minute": s.start_minute,
                "duration_minutes": s.duration_minutes,
            }
            for s in data.slots
        ],
        "rooms": [
            {"code": r.code, "building": r.building, "capacity": r.capacity, "row": r.row}
            for r in sorted(data.rooms.values(), key=lambda x: x.code)
        ],
        "sections": [
            {
                "code": s.code,
                "program": s.program,
                "year": s.year,
                "enrollment": s.enrollment,
                "display_name": s.display_name,
                "row": s.row,
                "department": s.department,
            }
            for s in sorted(data.sections.values(), key=lambda x: x.code)
        ],
        "invigilators": [
            {"name": i.name, "available_days": list(i.available_days), "row": i.row}
            for i in sorted(data.invigilators.values(), key=lambda x: x.name)
        ],
        "exams": [
            {
                "code": e.code,
                "course_code": e.course_code,
                "course_name": e.course_name,
                "section_codes": list(e.section_codes),
                "common_group": e.common_group,
                "invigilators": list(e.invigilators),
                "min_capacity": e.min_capacity,
                "allowed_slot_codes": list(e.allowed_slot_codes),
                "fixed_day": e.fixed_day,
                "fixed_slot_code": e.fixed_slot_code,
                "row": e.row,
            }
            for e in data.exams
        ],
    }


def deserialize_exam_import_data(snapshot: dict[str, Any]) -> ExamImportData:
    """Reconstruct ``ExamImportData`` from a stored ``TTVersion.exam_snapshot_json``."""
    raw_settings = snapshot.get("settings") or {}
    settings = ExamSettings(
        title=str(raw_settings.get("title") or "Examination Schedule"),
        exam_days=tuple(str(d) for d in (raw_settings.get("exam_days") or ())),
        solver_time_limit_seconds=int(raw_settings.get("solver_time_limit_seconds", 60)),
        random_seed=(
            int(raw_settings["random_seed"])
            if raw_settings.get("random_seed") is not None
            else None
        ),
        exam_duration_minutes=int(raw_settings.get("exam_duration_minutes", 90)),
        w_exam_room_stability=int(raw_settings.get("w_exam_room_stability", 30)),
        min_rest_days=int(raw_settings.get("min_rest_days", 0)),
        min_rest_days_hard=bool(raw_settings.get("min_rest_days_hard", False)),
        seating_ratio=float(raw_settings.get("seating_ratio", 1.0)),
        use_ethiopian_clock=bool(raw_settings.get("use_ethiopian_clock", True)),
        semester=str(raw_settings.get("semester") or ""),
    )
    slots = tuple(
        ExamSlot(
            code=str(s["code"]),
            label=str(s["label"]),
            order=int(s.get("order", idx)),
            row=int(s.get("row", idx + 2)),
            start_minute=(
                int(s["start_minute"]) if s.get("start_minute") is not None else None
            ),
            duration_minutes=(
                int(s["duration_minutes"]) if s.get("duration_minutes") is not None else None
            ),
        )
        for idx, s in enumerate(snapshot.get("slots") or ())
    )
    rooms = {
        normalize_key(str(r["code"])): ExamRoom(
            code=str(r["code"]),
            building=str(r.get("building") or ""),
            capacity=int(r["capacity"]),
            row=int(r.get("row", idx + 2)),
        )
        for idx, r in enumerate(snapshot.get("rooms") or ())
    }
    sections = {
        normalize_key(str(s["code"])): ExamSection(
            code=str(s["code"]),
            program=str(s.get("program") or ""),
            year=int(s.get("year", 1)),
            enrollment=int(s.get("enrollment", 0)),
            display_name=str(s.get("display_name") or s["code"]),
            row=int(s.get("row", idx + 2)),
            department=str(s.get("department") or ""),
        )
        for idx, s in enumerate(snapshot.get("sections") or ())
    }
    invigilators = {
        normalize_key(str(i["name"])): ExamInvigilator(
            name=str(i["name"]),
            available_days=tuple(str(d) for d in (i.get("available_days") or ())),
            row=int(i.get("row", idx + 2)),
        )
        for idx, i in enumerate(snapshot.get("invigilators") or ())
    }
    exams = tuple(
        ExamItem(
            code=str(e["code"]),
            course_code=str(e.get("course_code") or ""),
            course_name=str(e.get("course_name") or ""),
            section_codes=tuple(str(c) for c in (e.get("section_codes") or ())),
            common_group=str(e.get("common_group") or ""),
            invigilators=tuple(str(n) for n in (e.get("invigilators") or ())),
            min_capacity=int(e.get("min_capacity", 1)),
            row=int(e.get("row", idx + 2)),
            allowed_slot_codes=tuple(str(c) for c in (e.get("allowed_slot_codes") or ())),
            fixed_day=str(e.get("fixed_day") or ""),
            fixed_slot_code=str(e.get("fixed_slot_code") or ""),
        )
        for idx, e in enumerate(snapshot.get("exams") or ())
    )
    return ExamImportData(
        settings=settings,
        slots=slots,
        rooms=rooms,
        sections=sections,
        invigilators=invigilators,
        exams=exams,
    )


def load_exam_version_data(db: Session, version: TTVersion) -> ExamImportData:
    """Load an exam version's immutable setup snapshot, falling back to live term data."""
    if version.exam_snapshot_json:
        return deserialize_exam_import_data(version.exam_snapshot_json)
    return load_term_exam_data(db, version.term_id)


def _next_version_number(db: Session, term_id: int, schedule_type: str) -> int:
    current = db.scalar(
        select(func.max(TTVersion.version_number)).where(
            TTVersion.term_id == term_id,
            TTVersion.schedule_type == schedule_type,
        )
    )
    return int(current or 0) + 1


def _enforce_version_cap(
    db: Session,
    term_id: int,
    schedule_type: str,
    *,
    protected_version_id: int | None = None,
    max_versions: int = MAX_KEPT_VERSIONS,
) -> int | None:
    """Drop the worst-objective non-published draft when over ``max_versions``."""
    versions = list(
        db.scalars(
            select(TTVersion)
            .where(
                TTVersion.term_id == term_id,
                TTVersion.schedule_type == schedule_type,
            )
            .order_by(TTVersion.version_number)
        )
    )
    candidates = [
        VersionCandidate(
            version_id=v.id,
            objective=float(v.objective_value) if v.objective_value is not None else float("inf"),
            placements=(),
            protected=(v.status == "published" or v.id == protected_version_id),
        )
        for v in versions
    ]
    drop_id = select_version_to_drop(candidates, max_versions=max_versions)
    if drop_id is not None:
        to_drop = db.get(TTVersion, drop_id)
        if to_drop is not None:
            db.delete(to_drop)
            db.flush()
    return drop_id


def save_solver_version(
    db: Session,
    term_id: int,
    solve_result: SolveResult,
    report: ValidationReport,
    *,
    seed: int | None = None,
    settings_snapshot: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
    created_by: int | None = None,
) -> tuple[TTVersion, int | None]:
    """Persist a class timetable solve as a new draft version, enforcing max 10 kept."""
    version_num = _next_version_number(db, term_id, "class")
    version = TTVersion(
        term_id=term_id,
        schedule_type="class",
        version_number=version_num,
        status="draft",
        seed=seed,
        settings_json=dict(settings_snapshot or {}),
        objective_value=solve_result.objective_value,
        objective_bound=solve_result.objective_bound,
        objective_gap_percent=solve_result.objective_gap_percent,
        solver_status=solve_result.status,
        runtime_ms=solve_result.runtime_ms,
        first_solution_ms=solve_result.first_solution_ms,
        metrics_json=dict(metrics or {}),
        manually_edited=False,
        created_by=created_by,
    )
    db.add(version)
    db.flush()

    _write_class_placements(db, term_id, version.id, solve_result.placements)
    _write_violations(db, version.id, report)

    dropped_id = _enforce_version_cap(db, term_id, "class", protected_version_id=version.id)
    db.flush()
    return version, dropped_id


def save_exam_version(
    db: Session,
    term_id: int,
    exam_result: ExamSolveResult,
    report: ValidationReport,
    *,
    settings_snapshot: dict[str, Any] | None = None,
    exam_snapshot: dict[str, Any] | None = None,
    created_by: int | None = None,
) -> tuple[TTVersion, int | None]:
    """Persist an exam solve as a new draft version, enforcing max 10 kept."""
    version_num = _next_version_number(db, term_id, "exam")
    version = TTVersion(
        term_id=term_id,
        schedule_type="exam",
        version_number=version_num,
        status="draft",
        seed=exam_result.seed,
        settings_json=dict(settings_snapshot or {}),
        objective_value=exam_result.objective_value,
        solver_status=exam_result.status,
        runtime_ms=exam_result.runtime_ms,
        metrics_json={},
        exam_snapshot_json=exam_snapshot,
        manually_edited=False,
        created_by=created_by,
    )
    db.add(version)
    db.flush()

    exams_by_code = {
        normalize_key(e.code): e
        for e in db.scalars(select(TTExam).where(TTExam.term_id == term_id))
    }
    slots_by_code = {
        normalize_key(s.code): s
        for s in db.scalars(select(TTExamSlot).where(TTExamSlot.term_id == term_id))
    }
    rooms_by_code = {
        normalize_key(r.code): r
        for r in db.scalars(select(TTRoom).where(TTRoom.term_id == term_id))
    }
    for p in exam_result.placements:
        exam = exams_by_code[normalize_key(p.exam_code)]
        slot = slots_by_code[normalize_key(p.slot_code)]
        room = rooms_by_code[normalize_key(p.room_code)]
        db.add(
            TTExamPlacement(
                version_id=version.id,
                exam_id=exam.id,
                day_label=p.day,
                slot_id=slot.id,
                room_id=room.id,
            )
        )
    _write_violations(db, version.id, report)

    dropped_id = _enforce_version_cap(db, term_id, "exam", protected_version_id=version.id)
    db.flush()
    return version, dropped_id


def _write_class_placements(
    db: Session, term_id: int, version_id: int, placements: tuple[Placement, ...]
) -> None:
    offerings_by_code = {
        normalize_key(o.code): o
        for o in db.scalars(select(TTOffering).where(TTOffering.term_id == term_id))
    }
    rooms_by_code = {
        normalize_key(r.code): r
        for r in db.scalars(select(TTRoom).where(TTRoom.term_id == term_id))
    }
    block_by_start = {
        tb.start_minute: tb.code
        for tb in db.scalars(
            select(TTTimeBlock).where(TTTimeBlock.term_id == term_id, TTTimeBlock.kind == "teaching")
        )
    }
    for p in placements:
        offering = offerings_by_code[normalize_key(p.session_code)]
        room = rooms_by_code[normalize_key(p.room_code)]
        db.add(
            TTPlacedSession(
                version_id=version_id,
                offering_id=offering.id,
                occurrence=p.occurrence,
                day=p.day,
                start_minute=p.start,
                end_minute=p.end,
                start_period_code=block_by_start.get(p.start, ""),
                room_id=room.id,
                group_code=offering.group_code,
            )
        )


def _write_violations(db: Session, version_id: int, report: ValidationReport) -> None:
    for v in report.violations:
        db.add(TTViolation(version_id=version_id, kind=v.kind, message=v.message))


def load_version_placements(db: Session, version_id: int) -> tuple[Placement, ...]:
    rows = list(
        db.scalars(
            select(TTPlacedSession)
            .options(selectinload(TTPlacedSession.offering), selectinload(TTPlacedSession.room))
            .where(TTPlacedSession.version_id == version_id)
            .order_by(TTPlacedSession.day, TTPlacedSession.start_minute, TTPlacedSession.id)
        )
    )
    return tuple(
        Placement(
            session_code=row.offering.code,
            occurrence=row.occurrence,
            day=row.day,
            start=row.start_minute,
            end=row.end_minute,
            room_code=row.room.code,
        )
        for row in rows
    )


def load_exam_version_placements(db: Session, version_id: int) -> tuple[ExamPlacement, ...]:
    rows = list(
        db.scalars(
            select(TTExamPlacement)
            .options(
                selectinload(TTExamPlacement.exam),
                selectinload(TTExamPlacement.slot),
                selectinload(TTExamPlacement.room),
            )
            .where(TTExamPlacement.version_id == version_id)
            .order_by(TTExamPlacement.id)
        )
    )
    if rows:
        return tuple(
            ExamPlacement(
                exam_code=row.exam.code,
                day=row.day_label,
                slot_code=row.slot.code,
                room_code=row.room.code,
            )
            for row in rows
        )
    version = db.get(TTVersion, version_id)
    if version is not None and isinstance((version.metrics_json or {}).get("imported_placements"), list):
        return tuple(
            ExamPlacement(
                exam_code=str(item["exam_code"]),
                day=str(item["day"]),
                slot_code=str(item["slot_code"]),
                room_code=str(item["room_code"]),
            )
            for item in version.metrics_json["imported_placements"]
        )
    return ()


def save_imported_exam_draft_version(
    db: Session,
    term_id: int,
    exam_data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
    violations: list[dict[str, Any]],
    *,
    settings_snapshot: dict[str, Any] | None = None,
    created_by: int | None = None,
) -> tuple[TTVersion, int | None]:
    """Persist an imported BDU flat-sheet exam schedule as a draft version without mutating term master data."""
    next_num = _next_version_number(db, term_id, "exam")
    version = TTVersion(
        term_id=term_id,
        schedule_type="exam",
        version_number=next_num,
        status="draft",
        seed=None,
        settings_json=dict(settings_snapshot or {}),
        solver_status="IMPORTED",
        objective_value=None,
        runtime_ms=0,
        metrics_json={
            "imported_placements": [
                {
                    "exam_code": p.exam_code,
                    "day": p.day,
                    "slot_code": p.slot_code,
                    "room_code": p.room_code,
                }
                for p in placements
            ]
        },
        exam_snapshot_json=serialize_exam_import_data(exam_data),
        manually_edited=False,
        created_by=created_by,
    )
    db.add(version)
    db.flush()
    for v in violations:
        db.add(
            TTViolation(
                version_id=version.id,
                kind=str(v["kind"]),
                message=str(v["message"]),
            )
        )
    dropped_id = _enforce_version_cap(db, term_id, "exam", protected_version_id=version.id)
    db.flush()
    return version, dropped_id


def replace_version_placements(
    db: Session,
    version: TTVersion,
    placements: tuple[Placement, ...],
    report: ValidationReport,
    *,
    manually_edited: bool = True,
    metrics: dict[str, Any] | None = None,
) -> None:
    """Replace placed sessions and violations atomically after a manual adjustment."""
    db.execute(delete(TTPlacedSession).where(TTPlacedSession.version_id == version.id))
    db.execute(delete(TTViolation).where(TTViolation.version_id == version.id))
    db.flush()
    _write_class_placements(db, version.term_id, version.id, placements)
    _write_violations(db, version.id, report)
    version.manually_edited = manually_edited
    if metrics is not None:
        version.metrics_json = dict(metrics)
    db.flush()


def publish_version(
    db: Session, version_id: int, *, actor_id: int | None = None
) -> TTVersion:
    """Publish one version, refusing if violations exist and unpublishing any prior one."""
    version = db.get(TTVersion, version_id)
    if version is None:
        raise LookupError(f"Version {version_id} not found.")

    violation_count = db.scalar(
        select(func.count(TTViolation.id)).where(TTViolation.version_id == version.id)
    )
    if int(violation_count or 0) > 0:
        raise ValueError(
            f"Cannot publish version {version.version_number}: {violation_count} violation(s) remain."
        )

    # Unpublish any currently published version for the same (term_id, schedule_type)
    existing_pub = db.scalars(
        select(TTVersion).where(
            TTVersion.term_id == version.term_id,
            TTVersion.schedule_type == version.schedule_type,
            TTVersion.status == "published",
            TTVersion.id != version.id,
        )
    )
    for other in existing_pub:
        other.status = "draft"
        other.published_at = None
        other.published_by = None
    db.flush()

    version.status = "published"
    version.published_at = _utcnow()
    version.published_by = actor_id
    db.flush()
    return version


def unpublish_version(db: Session, version_id: int) -> TTVersion:
    version = db.get(TTVersion, version_id)
    if version is None:
        raise LookupError(f"Version {version_id} not found.")
    version.status = "draft"
    version.published_at = None
    version.published_by = None
    db.flush()
    return version


def mark_running_jobs_failed(db: Session) -> int:
    """Startup recovery: mark any generation job left in 'running' as 'failed'."""
    running = list(
        db.scalars(select(TTGenerationJob).where(TTGenerationJob.status == "running"))
    )
    now = _utcnow()
    for job in running:
        job.status = "failed"
        job.error_message = "Job interrupted by server restart."
        job.finished_at = now
    if running:
        db.flush()
    return len(running)


# ------------------------------------------------------------------ normalized manual edit history

MAX_EDIT_HISTORY = 100


def _manual_meta(version: TTVersion) -> dict[str, int]:
    raw = (version.settings_json or {}).get("_manual_meta")
    if isinstance(raw, dict):
        return {
            "revision": int(raw.get("revision") or 0),
            "trimmed_count": int(raw.get("trimmed_count") or 0),
            "next_seq": int(raw.get("next_seq") or 1),
        }
    return {"revision": 0, "trimmed_count": 0, "next_seq": 1}


def _write_manual_meta(version: TTVersion, meta: dict[str, int]) -> None:
    updated = dict(version.settings_json or {})
    updated.pop("_manual_history", None)  # ensure legacy inline list is never written
    updated["_manual_meta"] = {
        "revision": int(meta["revision"]),
        "trimmed_count": int(meta["trimmed_count"]),
        "next_seq": int(meta["next_seq"]),
    }
    version.settings_json = updated


def version_last_modified_token(version: TTVersion) -> str:
    return f"rev-{_manual_meta(version)['revision']}"


def bump_version_revision(version: TTVersion) -> str:
    meta = _manual_meta(version)
    meta["revision"] += 1
    _write_manual_meta(version, meta)
    return f"rev-{meta['revision']}"


def list_manual_edits(db: Session, version_id: int) -> list[TTManualEdit]:
    return list(
        db.scalars(
            select(TTManualEdit)
            .where(TTManualEdit.version_id == version_id)
            .order_by(TTManualEdit.seq)
        )
    )


def record_manual_edit_row(
    db: Session,
    version: TTVersion,
    *,
    op: str,
    summary: str,
    actor_id: int | None,
    before_dicts: list[dict[str, Any]],
    after_dicts: list[dict[str, Any]],
    max_entries: int = MAX_EDIT_HISTORY,
) -> TTManualEdit:
    """Persist one manual edit in ``tt_manual_edits``, truncating redo tail and capping at ``max_entries``."""
    # Clear any undone redo-tail entries before appending a new branch of edits
    db.execute(
        delete(TTManualEdit).where(
            TTManualEdit.version_id == version.id,
            TTManualEdit.is_active.is_(False),
        )
    )
    db.flush()

    meta = _manual_meta(version)
    seq = meta["next_seq"]
    meta["next_seq"] = seq + 1

    row = TTManualEdit(
        version_id=version.id,
        seq=seq,
        op=op,
        summary=summary,
        actor_id=actor_id,
        before_json=list(before_dicts),
        after_json=list(after_dicts),
        is_active=True,
        created_at=_utcnow(),
    )
    db.add(row)
    db.flush()

    # Enforce 100-entry cap by dropping oldest rows
    rows = list_manual_edits(db, version.id)
    if len(rows) > max_entries:
        overflow = len(rows) - max_entries
        drop_ids = [r.id for r in rows[:overflow]]
        db.execute(delete(TTManualEdit).where(TTManualEdit.id.in_(drop_ids)))
        meta["trimmed_count"] += overflow
        db.flush()

    meta["revision"] += 1
    _write_manual_meta(version, meta)
    return row


def get_next_undo_row(db: Session, version_id: int) -> TTManualEdit | None:
    return db.scalar(
        select(TTManualEdit)
        .where(TTManualEdit.version_id == version_id, TTManualEdit.is_active.is_(True))
        .order_by(TTManualEdit.seq.desc())
        .limit(1)
    )


def get_next_redo_row(db: Session, version_id: int) -> TTManualEdit | None:
    return db.scalar(
        select(TTManualEdit)
        .where(TTManualEdit.version_id == version_id, TTManualEdit.is_active.is_(False))
        .order_by(TTManualEdit.seq.asc())
        .limit(1)
    )


def mark_edit_undone(db: Session, version: TTVersion, row: TTManualEdit) -> bool:
    """Mark one edit inactive, bump revision, and return whether the version remains manually edited."""
    row.is_active = False
    meta = _manual_meta(version)
    meta["revision"] += 1
    _write_manual_meta(version, meta)
    db.flush()
    remaining_active = db.scalar(
        select(func.count(TTManualEdit.id)).where(
            TTManualEdit.version_id == version.id, TTManualEdit.is_active.is_(True)
        )
    )
    return int(remaining_active or 0) > 0 or meta["trimmed_count"] > 0


def mark_edit_redone(db: Session, version: TTVersion, row: TTManualEdit) -> None:
    row.is_active = True
    meta = _manual_meta(version)
    meta["revision"] += 1
    _write_manual_meta(version, meta)
    db.flush()


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def serialize_version_history(db: Session, version: TTVersion) -> dict[str, Any]:
    meta = _manual_meta(version)
    rows = list_manual_edits(db, version.id)
    active_count = sum(1 for r in rows if r.is_active)
    trimmed_count = meta["trimmed_count"]
    return {
        "last_modified": f"rev-{meta['revision']}",
        "can_undo": active_count > 0,
        "can_redo": active_count < len(rows),
        "cursor": active_count,
        "history_limit": MAX_EDIT_HISTORY,
        "history_trimmed": trimmed_count > 0,
        "trimmed_count": trimmed_count,
        "edit_history": [
            {
                "seq": r.seq,
                "op": r.op,
                "summary": r.summary,
                "actor_id": r.actor_id,
                "timestamp": _iso_utc(r.created_at),
                "active": bool(r.is_active),
            }
            for r in rows
        ],
    }

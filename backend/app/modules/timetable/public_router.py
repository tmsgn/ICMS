"""Unauthenticated public read-only timetable endpoints (T9).

Rules:
- Returns ONLY the PUBLISHED version (never drafts).
- Never exposes violations, internal solver settings, seeds, or officer-only fields.
- Filters by section.department_id (term-wide published version).
- Section-only view (no public teacher view per TODO(rule) in 0002-timetable-port-plan.md).
- Returns 404 when no published timetable exists.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.db import get_db
from app.core.faculties import Faculty, get_faculty_by_code

from .engine.ethiopian import (
    ethiopian_weekday,
    format_ethiopian_clock,
    format_ethiopian_date,
    format_ethiopian_short,
    try_parse_ethiopian_date,
)
from .engine.exam import effective_exam_days, is_early_exam_date
from .engine.keys import normalize_key
from .export import section_cell_lines
from .layout import block_label, build_day_grid, section_display
from .models import TTDepartment, TTSection, TTTerm, TTVersion
from .repository import (
    load_exam_version_data,
    load_exam_version_placements,
    load_term_import_data,
    load_version_placements,
)

public_router = APIRouter(prefix="/public/timetable", tags=["public-timetable"])


def _iso_utc(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def _faculty_payload(faculty: Faculty | None) -> dict[str, str] | None:
    if faculty is None:
        return None
    return {
        "code": faculty.code,
        "name": faculty.name,
        "short_name": faculty.short_name,
    }


def _latest_published_version(
    db: Session,
    term_id: int | None,
    *,
    schedule_type: str = "class",
    exam_kind: str | None = None,
    faculty_id: int | None = None,
) -> TTVersion | None:
    stmt = (
        select(TTVersion)
        .join(TTTerm, TTVersion.term_id == TTTerm.id)
        .where(TTVersion.schedule_type == schedule_type, TTVersion.status == "published")
        .order_by(TTVersion.published_at.desc(), TTVersion.id.desc())
    )
    if term_id is not None:
        stmt = stmt.where(TTVersion.term_id == term_id)
    if exam_kind is not None and schedule_type == "exam":
        stmt = stmt.where(TTVersion.exam_kind == exam_kind)
    if faculty_id is not None:
        stmt = stmt.where(TTTerm.faculty_id == faculty_id)
    return db.scalar(stmt)


def _published_exam_kinds_for_faculty(db: Session, faculty_id: int | None) -> list[str]:
    stmt = (
        select(TTVersion.exam_kind)
        .join(TTTerm, TTVersion.term_id == TTTerm.id)
        .where(TTVersion.schedule_type == "exam", TTVersion.status == "published")
    )
    if faculty_id is not None:
        stmt = stmt.where(TTTerm.faculty_id == faculty_id)
    kinds = {str(k or "mid") for k in db.scalars(stmt) if k}
    ordered = [k for k in ("mid", "final") if k in kinds]
    return ordered or sorted(kinds)


def _list_public_faculties(
    db: Session, *, schedule_type: str, exam_kind: str | None = None
) -> list[dict[str, Any]]:
    stmt = (
        select(TTVersion)
        .options(selectinload(TTVersion.term).selectinload(TTTerm.faculty))
        .where(TTVersion.schedule_type == schedule_type, TTVersion.status == "published")
        .order_by(TTVersion.published_at.desc(), TTVersion.id.desc())
    )
    if exam_kind is not None and schedule_type == "exam":
        stmt = stmt.where(TTVersion.exam_kind == exam_kind)
    published_versions = list(db.scalars(stmt))
    # Pick the latest published version per faculty, tracking all published exam kinds.
    by_faculty: dict[int, tuple[Faculty, TTVersion]] = {}
    kinds_by_faculty: dict[int, set[str]] = {}
    for ver in published_versions:
        term = ver.term
        if term is None or term.faculty is None or not term.faculty.is_active:
            continue
        if schedule_type == "exam":
            kinds_by_faculty.setdefault(term.faculty_id, set()).add(ver.exam_kind or "mid")
        if term.faculty_id not in by_faculty:
            by_faculty[term.faculty_id] = (term.faculty, ver)

    out: list[dict[str, Any]] = []
    for faculty, ver in by_faculty.values():
        if schedule_type == "exam":
            exam_data = load_exam_version_data(db, ver)
            placements = load_exam_version_placements(db, ver.id)
            exams_by_code = {normalize_key(e.code): e for e in exam_data.exams}
            sched_sec_keys = {
                normalize_key(sc)
                for p in placements
                if (ex := exams_by_code.get(normalize_key(p.exam_code))) is not None
                for sc in ex.section_codes
            }
            sections = list(
                db.scalars(
                    select(TTSection).where(TTSection.term_id == ver.term_id)
                )
            )
            dept_ids = {
                sec.department_id
                for sec in sections
                if not sched_sec_keys or normalize_key(sec.code) in sched_sec_keys
            }
        else:
            dept_ids = set(
                db.scalars(
                    select(TTSection.department_id)
                    .where(TTSection.term_id == ver.term_id)
                    .distinct()
                )
            )
        entry: dict[str, Any] = {
            "code": faculty.code,
            "name": faculty.name,
            "short_name": faculty.short_name,
            "departments_count": len(dept_ids),
        }
        if schedule_type == "exam":
            f_kinds = kinds_by_faculty.get(faculty.id, set())
            entry["available_exam_kinds"] = [k for k in ("mid", "final") if k in f_kinds]
        out.append(entry)
    return sorted(out, key=lambda item: item["name"])


def _resolve_faculty_filter(db: Session, faculty_code: str | None) -> Faculty | None:
    if not faculty_code or not faculty_code.strip():
        return None
    faculty = get_faculty_by_code(db, faculty_code)
    if faculty is None or not faculty.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Faculty not found.",
        )
    return faculty


@public_router.get("/faculties")
def list_public_faculties(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """List active faculties that have at least one published class timetable."""
    return _list_public_faculties(db, schedule_type="class")


@public_router.get("/exams/faculties")
def list_public_exam_faculties(
    exam_kind: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List active faculties that have at least one published exam schedule."""
    norm_kind = exam_kind.strip().casefold() if exam_kind and exam_kind.strip() else None
    if norm_kind is not None and norm_kind not in {"mid", "final"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="exam_kind must be 'mid' or 'final'.",
        )
    return _list_public_faculties(db, schedule_type="exam", exam_kind=norm_kind)


@public_router.get("/departments")
def list_public_departments(
    term_id: int | None = Query(default=None),
    faculty_code: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List departments that have sections in a published timetable."""
    faculty_filter = _resolve_faculty_filter(db, faculty_code)
    version = _latest_published_version(
        db, term_id, faculty_id=faculty_filter.id if faculty_filter is not None else None
    )
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No published timetable is available.",
        )
    term = db.scalar(
        select(TTTerm).options(selectinload(TTTerm.faculty)).where(TTTerm.id == version.term_id)
    )
    faculty_info = _faculty_payload(term.faculty if term else None)
    sections = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == version.term_id)
            .order_by(TTSection.code)
        )
    )
    by_dept: dict[int, dict[str, Any]] = {}
    for sec in sections:
        dept = sec.department
        if dept is None:
            continue
        entry = by_dept.setdefault(
            dept.id,
            {
                "id": dept.id,
                "code": dept.code,
                "name": dept.name,
                "faculty": faculty_info,
                "sections": [],
            },
        )
        entry["sections"].append(
            {
                "code": sec.code,
                "display_name": sec.display_name or sec.code,
                "program": sec.program,
                "year": sec.year,
            }
        )
    return sorted(by_dept.values(), key=lambda item: item["name"])


@public_router.get("/departments/{department_code}/sections/{section_code}")
def get_public_section_timetable(
    department_code: str,
    section_code: str,
    term_id: int | None = Query(default=None),
    faculty_code: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the published read-only JSON grid for one department & section."""
    faculty_filter = _resolve_faculty_filter(db, faculty_code)
    version = _latest_published_version(
        db, term_id, faculty_id=faculty_filter.id if faculty_filter is not None else None
    )
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No published timetable is available.",
        )

    term = db.scalar(
        select(TTTerm).options(selectinload(TTTerm.faculty)).where(TTTerm.id == version.term_id)
    )
    dept_stmt = select(TTDepartment).where(TTDepartment.code == department_code.strip().upper())
    if term is not None:
        dept_stmt = dept_stmt.where(TTDepartment.faculty_id == term.faculty_id)
    dept = db.scalar(dept_stmt)
    if dept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")

    sec_row = db.scalar(
        select(TTSection).where(
            TTSection.term_id == version.term_id,
            TTSection.department_id == dept.id,
            TTSection.code == section_code.strip(),
        )
    )
    if sec_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")

    data = load_term_import_data(db, version.term_id)
    placements = load_version_placements(db, version.id)
    engine_section = data.sections[normalize_key(sec_row.code)]

    grid = build_day_grid(
        data,
        engine_section.code,
        placements,
        kind="section",
        header_section=section_display(engine_section),
        lines_fn=lambda d, s, p: section_cell_lines(d, s, p, engine_section),
    )

    days = list(grid.columns)
    n_cols = 1 + len(days)
    cells_by_pos: dict[tuple[int, int], dict[str, Any]] = {}
    covered: set[tuple[int, int]] = set()
    for cell in grid.cells:
        row = cell.start_block
        col = 1 + cell.col
        for r in range(row, row + cell.rowspan):
            for c in range(col, col + cell.colspan):
                covered.add((r, c))
        if cell.kind == "reserved":
            res_label = cell.label or "Reserved"
            cells_by_pos[(row, col)] = {
                "type": "reserved",
                "rowspan": cell.rowspan,
                "colspan": cell.colspan,
                "label": res_label,
                "lines": [res_label],
            }
            continue
        lines: list[str] = []
        for idx, entry in enumerate(cell.entries):
            if idx:
                lines.append("")
            lines.extend(entry.lines)
        cells_by_pos[(row, col)] = {
            "type": "session",
            "rowspan": cell.rowspan,
            "colspan": cell.colspan,
            "lines": lines,
        }

    rows: list[list[dict[str, Any]]] = []
    for row_idx, block in enumerate(data.time_blocks):
        label = block_label(data, block)
        if block.kind == "lunch":
            rows.append([{"type": "lunch", "colspan": n_cols, "label": "Lunch break", "time": label}])
            continue
        row_cells: list[dict[str, Any]] = [{"type": "time", "label": label}]
        for col in range(1, n_cols):
            if (row_idx, col) in cells_by_pos:
                row_cells.append(cells_by_pos[(row_idx, col)])
            elif (row_idx, col) not in covered:
                row_cells.append({"type": "empty"})
        rows.append(row_cells)

    # Strictly public payload: no violations, drafts, seeds, internal settings, or officer metadata.
    return {
        "term_name": term.name if term else "",
        "faculty": _faculty_payload(term.faculty if term else None),
        "department": {"code": dept.code, "name": dept.name},
        "section": {
            "code": sec_row.code,
            "display_name": sec_row.display_name or sec_row.code,
            "program": sec_row.program,
            "year": sec_row.year,
        },
        "days": days,
        "rows": rows,
        "published_at": _iso_utc(version.published_at),
    }


# ------------------------------------------------------------------ public published exam endpoints


@public_router.get("/exams/departments")
def list_public_exam_departments(
    term_id: int | None = Query(default=None),
    faculty_code: str | None = Query(default=None),
    exam_kind: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """List departments & sections that have exams in a published exam schedule (no auth)."""
    norm_kind = exam_kind.strip().casefold() if exam_kind and exam_kind.strip() else None
    if norm_kind is not None and norm_kind not in {"mid", "final"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="exam_kind must be 'mid' or 'final'.",
        )
    faculty_filter = _resolve_faculty_filter(db, faculty_code)
    version = _latest_published_version(
        db,
        term_id,
        schedule_type="exam",
        exam_kind=norm_kind,
        faculty_id=faculty_filter.id if faculty_filter is not None else None,
    )
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No published exam schedule is available.",
        )

    term = db.scalar(
        select(TTTerm).options(selectinload(TTTerm.faculty)).where(TTTerm.id == version.term_id)
    )
    faculty_info = _faculty_payload(term.faculty if term else None)
    available_kinds = _published_exam_kinds_for_faculty(
        db, term.faculty_id if term else None
    )

    exam_data = load_exam_version_data(db, version)
    placements = load_exam_version_placements(db, version.id)
    exams_by_code = {normalize_key(e.code): e for e in exam_data.exams}
    scheduled_section_keys: set[str] = set()
    for p in placements:
        ex = exams_by_code.get(normalize_key(p.exam_code))
        if ex is not None:
            for sc in ex.section_codes:
                scheduled_section_keys.add(normalize_key(sc))

    sections = list(
        db.scalars(
            select(TTSection)
            .options(selectinload(TTSection.department))
            .where(TTSection.term_id == version.term_id)
            .order_by(TTSection.code)
        )
    )
    by_dept: dict[int, dict[str, Any]] = {}
    for sec in sections:
        if scheduled_section_keys and normalize_key(sec.code) not in scheduled_section_keys:
            continue
        dept = sec.department
        if dept is None:
            continue
        entry = by_dept.setdefault(
            dept.id,
            {
                "id": dept.id,
                "code": dept.code,
                "name": dept.name,
                "faculty": faculty_info,
                "exam_kind": version.exam_kind or "mid",
                "available_exam_kinds": available_kinds,
                "sections": [],
            },
        )
        entry["sections"].append(
            {
                "code": sec.code,
                "display_name": sec.display_name or sec.code,
                "program": sec.program,
                "year": sec.year,
            }
        )
    return sorted(by_dept.values(), key=lambda item: item["name"])


@public_router.get("/exams/departments/{department_code}/sections/{section_code}")
def get_public_section_exams(
    department_code: str,
    section_code: str,
    term_id: int | None = Query(default=None),
    faculty_code: str | None = Query(default=None),
    exam_kind: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the published read-only exam list for one section (strictly NO invigilators/teachers/internal fields)."""
    norm_kind = exam_kind.strip().casefold() if exam_kind and exam_kind.strip() else None
    if norm_kind is not None and norm_kind not in {"mid", "final"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="exam_kind must be 'mid' or 'final'.",
        )
    faculty_filter = _resolve_faculty_filter(db, faculty_code)
    version = _latest_published_version(
        db,
        term_id,
        schedule_type="exam",
        exam_kind=norm_kind,
        faculty_id=faculty_filter.id if faculty_filter is not None else None,
    )
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No published exam schedule is available.",
        )

    term = db.scalar(
        select(TTTerm).options(selectinload(TTTerm.faculty)).where(TTTerm.id == version.term_id)
    )
    available_kinds = _published_exam_kinds_for_faculty(
        db, term.faculty_id if term else None
    )
    dept_stmt = select(TTDepartment).where(TTDepartment.code == department_code.strip().upper())
    if term is not None:
        dept_stmt = dept_stmt.where(TTDepartment.faculty_id == term.faculty_id)
    dept = db.scalar(dept_stmt)
    if dept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")

    sec_row = db.scalar(
        select(TTSection).where(
            TTSection.term_id == version.term_id,
            TTSection.department_id == dept.id,
            TTSection.code == section_code.strip(),
        )
    )
    if sec_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found.")

    exam_data = load_exam_version_data(db, version)
    placements = load_exam_version_placements(db, version.id)
    exams_by_code = {normalize_key(e.code): e for e in exam_data.exams}
    slots_by_code = {normalize_key(s.code): s for s in exam_data.slots}
    all_exam_days = effective_exam_days(exam_data)
    normal_exam_days = tuple(exam_data.settings.exam_days)
    day_order = {normalize_key(d): i for i, d in enumerate(all_exam_days)}
    slot_order = {normalize_key(s.code): (s.order, s.code) for s in exam_data.slots}
    use_eth = bool(exam_data.settings.use_ethiopian_clock)
    sec_key = normalize_key(sec_row.code)

    sec_placements = [
        p
        for p in placements
        if (ex := exams_by_code.get(normalize_key(p.exam_code))) is not None
        and sec_key in {normalize_key(c) for c in ex.section_codes}
    ]
    sec_placements.sort(
        key=lambda p: (
            day_order.get(normalize_key(p.day), len(day_order)),
            slot_order.get(normalize_key(p.slot_code), (999999, p.slot_code)),
            p.exam_code,
        )
    )

    exam_rows: list[dict[str, Any]] = []
    for p in sec_placements:
        ex = exams_by_code[normalize_key(p.exam_code)]
        sl = slots_by_code.get(normalize_key(p.slot_code))
        ed = try_parse_ethiopian_date(p.day)
        if sl is not None and sl.start_minute is not None:
            if use_eth:
                time_str = f"{format_ethiopian_clock(sl.start_minute)} EC"
            else:
                h, m = divmod(sl.start_minute, 60)
                time_str = f"{h:02d}:{m:02d}"
        else:
            time_str = sl.label if sl else p.slot_code

        exam_rows.append(
            {
                "date": format_ethiopian_short(ed) if ed is not None else p.day,
                "date_display": format_ethiopian_date(ed) if ed is not None else p.day,
                "weekday": ethiopian_weekday(ed) if ed is not None else "",
                "time": time_str,
                "slot_label": sl.label if sl else p.slot_code,
                "course_code": ex.course_code,
                "course_title": ex.course_name,
                "room": p.room_code,
                "is_early_exception": is_early_exam_date(p.day, normal_exam_days),
            }
        )

    # Strictly public payload: NO invigilators, teachers, drafts, violations, seeds, settings, or user ids.
    return {
        "term_name": term.name if term else "",
        "academic_year": term.academic_year if term else "",
        "semester": term.semester if term else "",
        "exam_kind": version.exam_kind or "mid",
        "available_exam_kinds": available_kinds,
        "faculty": _faculty_payload(term.faculty if term else None),
        "department": {"code": dept.code, "name": dept.name},
        "section": {
            "code": sec_row.code,
            "display_name": sec_row.display_name or sec_row.code,
            "program": sec_row.program,
            "year": sec_row.year,
        },
        "exams": exam_rows,
        "published_at": _iso_utc(version.published_at),
    }

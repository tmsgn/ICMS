"""Timetable Excel importers integrated with ``app.core.imports``.

All timetable importers restrict access to ``timetable_officer`` and ``admin``.
Re-imports update existing rows and add new ones, never deleting omitted rows
unless ``allow_delete=True`` is explicitly passed.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.faculties import get_or_create_default_faculty
from app.core.imports import ImportBatch, ImportIssue, register_importer
from app.core.roles import ROLE_ADMIN, ROLE_TIMETABLE_OFFICER

from .campus import (
    create_new_campus_lecturer,
    get_or_create_campus_lecturer_exact,
    get_or_create_campus_room,
)
from .engine.keys import normalize_key
from .engine.models import ImportData
from .importer import read_workbook
from .models import (
    TTCampusLecturer,
    TTCourse,
    TTOffering,
    TTRoom,
    TTSection,
    TTTeacher,
    TTTerm,
    TTTimeBlock,
)
from .repository import get_or_create_department

TIMETABLE_IMPORT_ROLES: tuple[str, ...] = (ROLE_ADMIN,)

WORKBOOK_SETTING_DEFAULTS: dict[str, Any] = {
    "solver_time_limit_seconds": 120,
    "ethiopian_time_labels": False,
    "band_mode": False,
    "allow_single_period_in_band_mode": True,
    "allow_cross_band_sessions": False,
    "w_gap": 10,
    "w_day_length": 1,
    "w_home_room": 120,
    "w_extra_room": 80,
    "w_room_switch": 60,
    "w_afternoon": 20,
    "w_start": 8,
    "one_lab_per_half_day": True,
    "random_seed": None,
}

SETTING_PREVIEW_ORDER: tuple[str, ...] = (
    "working_days",
    "solver_time_limit_seconds",
    "band_mode",
    "allow_single_period_in_band_mode",
    "allow_cross_band_sessions",
    "one_lab_per_half_day",
    "ethiopian_time_labels",
    "w_home_room",
    "w_extra_room",
    "w_room_switch",
    "w_gap",
    "w_afternoon",
    "w_start",
    "w_day_length",
    "random_seed",
)

SETTING_PREVIEW_LABELS: dict[str, str] = {
    "working_days": "Working days",
    "solver_time_limit_seconds": "Solver time limit (seconds)",
    "band_mode": "BDU time-band alignment",
    "allow_single_period_in_band_mode": "Allow 1-period sessions in band mode",
    "allow_cross_band_sessions": "Allow sessions crossing band boundaries",
    "one_lab_per_half_day": "At most one lab block per half-day",
    "ethiopian_time_labels": "Ethiopian clock labels",
    "w_home_room": "Keep classes in home room",
    "w_extra_room": "Avoid extra rooms per week",
    "w_room_switch": "Avoid mid-half-day room switches",
    "w_gap": "Avoid student idle gaps",
    "w_afternoon": "Prefer morning lectures",
    "w_start": "Start student days early",
    "w_day_length": "Keep student days compact",
    "random_seed": "Default random seed",
}


def compute_workbook_settings_changes(
    term: TTTerm,
    data: ImportData,
    provided_settings_keys: frozenset[str],
) -> list[dict[str, Any]]:
    """Return settings explicitly present in the workbook that differ from current term values."""
    existing = term.default_settings or {}
    changes: list[dict[str, Any]] = []
    for key in SETTING_PREVIEW_ORDER:
        if key not in provided_settings_keys:
            continue
        if key == "working_days":
            current_val: Any = list(existing.get("working_days") or term.working_days or [1, 2, 3, 4, 5])
            new_val: Any = list(data.settings.working_days)
        else:
            current_val = existing[key] if key in existing else WORKBOOK_SETTING_DEFAULTS[key]
            new_val = getattr(data.settings, key)
        if new_val != current_val:
            changes.append(
                {
                    "key": key,
                    "label": SETTING_PREVIEW_LABELS[key],
                    "current_value": current_val,
                    "new_value": new_val,
                }
            )
    return changes


def _ensure_term(
    db: Session,
    term_name: str,
    *,
    term_id: int | None = None,
    faculty_id: int | None = None,
) -> TTTerm:
    if term_id is not None:
        term = db.get(TTTerm, term_id)
        if term is None:
            raise LookupError(f"Term {term_id} not found.")
        return term
    clean = term_name.strip() or "Default Term"
    resolved_faculty_id = (
        faculty_id if faculty_id is not None else get_or_create_default_faculty(db).id
    )
    existing = db.scalar(
        select(TTTerm).where(
            TTTerm.faculty_id == resolved_faculty_id,
            TTTerm.name == clean,
        )
    )
    if existing is not None:
        return existing
    term = TTTerm(
        faculty_id=resolved_faculty_id,
        name=clean,
        academic_year="",
        semester="",
        working_days=[1, 2, 3, 4, 5],
        default_settings={},
    )
    db.add(term)
    db.flush()
    return term


def upsert_import_data_into_term(
    db: Session,
    term: TTTerm,
    data: ImportData,
    *,
    import_batch_id: int | None = None,
    allow_delete: bool = False,
    provided_settings_keys: frozenset[str] | None = None,
    lecturer_resolutions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, int]:
    """Upsert a parsed ``ImportData`` into ``term`` (updates & adds; no deletes unless allow_delete).

    When ``provided_settings_keys`` is supplied, only keys explicitly present in
    the workbook's Settings sheet overwrite existing ``term.default_settings``
    values. Omitted keys retain their current term value (or receive the global
    default on a first import).
    """
    # Deprecated regen_* keys are intentionally NOT stored in default_settings
    parsed_map: dict[str, Any] = {
        "title": data.settings.title,
        "working_days": list(data.settings.working_days),
        "solver_time_limit_seconds": data.settings.solver_time_limit_seconds,
        "ethiopian_time_labels": data.settings.ethiopian_time_labels,
        "band_mode": data.settings.band_mode,
        "allow_single_period_in_band_mode": data.settings.allow_single_period_in_band_mode,
        "allow_cross_band_sessions": data.settings.allow_cross_band_sessions,
        "w_gap": data.settings.w_gap,
        "w_day_length": data.settings.w_day_length,
        "w_home_room": data.settings.w_home_room,
        "w_extra_room": data.settings.w_extra_room,
        "w_room_switch": data.settings.w_room_switch,
        "w_afternoon": data.settings.w_afternoon,
        "w_start": data.settings.w_start,
        "one_lab_per_half_day": data.settings.one_lab_per_half_day,
        "random_seed": data.settings.random_seed,
    }
    merged = dict(term.default_settings or {})
    if provided_settings_keys is None:
        term.working_days = list(data.settings.working_days)
        merged.update(parsed_map)
    else:
        if "working_days" in provided_settings_keys:
            term.working_days = list(data.settings.working_days)
        for key, parsed_val in parsed_map.items():
            if key in provided_settings_keys:
                merged[key] = parsed_val
            elif key not in merged:
                merged[key] = WORKBOOK_SETTING_DEFAULTS.get(key, parsed_val)
    term.default_settings = merged
    db.flush()

    counts = {
        "time_blocks": 0,
        "rooms": 0,
        "sections": 0,
        "courses": 0,
        "teachers": 0,
        "offerings": 0,
        "deleted": 0,
    }

    # 1. TimeBlocks
    existing_blocks = {
        normalize_key(b.code): b
        for b in db.scalars(select(TTTimeBlock).where(TTTimeBlock.term_id == term.id))
    }
    seen_block_keys: set[str] = set()
    for order, tb in enumerate(data.time_blocks):
        key = normalize_key(tb.code)
        seen_block_keys.add(key)
        row = existing_blocks.get(key)
        if row is None:
            row = TTTimeBlock(
                term_id=term.id,
                code=tb.code,
                start_minute=tb.start,
                end_minute=tb.end,
                kind=tb.kind,
                band=tb.band,
                label=tb.label,
                sort_order=order,
            )
            db.add(row)
        else:
            row.start_minute = tb.start
            row.end_minute = tb.end
            row.kind = tb.kind
            row.band = tb.band
            row.label = tb.label
            row.sort_order = order
        counts["time_blocks"] += 1

    # 2. Rooms
    existing_rooms = {
        normalize_key(r.code): r
        for r in db.scalars(select(TTRoom).where(TTRoom.term_id == term.id))
    }
    seen_room_keys: set[str] = set()
    for room in data.rooms.values():
        key = normalize_key(room.code)
        seen_room_keys.add(key)
        features = list(room.features)
        eff_room_types = list(room.effective_room_types)
        is_lab = any("lab" in rt.casefold() for rt in eff_room_types)
        has_proj = any(f.casefold() == "projector" for f in features)
        campus_room = get_or_create_campus_room(
            db,
            code=room.code,
            display_name=room.display_name,
            building=room.building,
            capacity=room.capacity,
            room_type=room.room_type,
            room_types=eff_room_types,
            features=features,
        )
        row = existing_rooms.get(key)
        if row is None:
            row = TTRoom(
                term_id=term.id,
                code=room.code,
                display_name=room.display_name,
                building=room.building,
                capacity=room.capacity,
                room_type=room.room_type,
                room_types=eff_room_types,
                is_lab=is_lab,
                has_projector=has_proj,
                features=features,
                campus_room_id=campus_room.id,
                import_batch_id=import_batch_id,
            )
            db.add(row)
            existing_rooms[key] = row
        else:
            row.display_name = room.display_name
            row.building = room.building
            row.capacity = room.capacity
            row.room_type = room.room_type
            row.room_types = eff_room_types
            row.is_lab = is_lab
            row.has_projector = has_proj
            row.features = features
            row.campus_room_id = campus_room.id
            row.import_batch_id = import_batch_id
        counts["rooms"] += 1
    db.flush()

    # 3. Sections
    existing_sections = {
        normalize_key(s.code): s
        for s in db.scalars(select(TTSection).where(TTSection.term_id == term.id))
    }
    seen_section_keys: set[str] = set()
    for sec in data.sections.values():
        key = normalize_key(sec.code)
        seen_section_keys.add(key)
        dept = get_or_create_department(
            db,
            sec.department or sec.program or "General",
            faculty_id=term.faculty_id,
        )
        home_room = existing_rooms.get(normalize_key(sec.home_room)) if sec.home_room else None
        eff_home_codes = list(sec.effective_home_rooms)
        block_by_start = {tb.start: tb.code for tb in data.time_blocks if tb.kind == "teaching"}
        block_by_end = {tb.end: tb.code for tb in data.time_blocks if tb.kind == "teaching"}
        reserved_json = [
            {
                "day": int(rs.day),
                "start_block": block_by_start.get(rs.start, ""),
                "end_block": block_by_end.get(rs.end, ""),
                "start_minute": int(rs.start),
                "end_minute": int(rs.end),
                "label": rs.label or "Reserved",
            }
            for rs in (sec.reserved_slots or ())
        ]
        row = existing_sections.get(key)
        if row is None:
            row = TTSection(
                term_id=term.id,
                department_id=dept.id,
                code=sec.code,
                display_name=sec.display_name,
                program=sec.program,
                year_of_study_label=str(sec.year),
                year=sec.year,
                enrollment=sec.enrollment,
                group1_enrollment=sec.group1_enrollment,
                group2_enrollment=sec.group2_enrollment,
                home_room_id=home_room.id if home_room else None,
                home_room_codes=eff_home_codes,
                reserved_slots=reserved_json,
                import_batch_id=import_batch_id,
            )
            db.add(row)
            existing_sections[key] = row
        else:
            row.department_id = dept.id
            row.display_name = sec.display_name
            row.program = sec.program
            row.year_of_study_label = str(sec.year)
            row.year = sec.year
            row.enrollment = sec.enrollment
            row.group1_enrollment = sec.group1_enrollment
            row.group2_enrollment = sec.group2_enrollment
            row.home_room_id = home_room.id if home_room else None
            row.home_room_codes = eff_home_codes
            row.reserved_slots = reserved_json
            row.import_batch_id = import_batch_id
        counts["sections"] += 1

    # 4. Courses
    existing_courses = {
        normalize_key(c.code): c
        for c in db.scalars(select(TTCourse).where(TTCourse.term_id == term.id))
    }
    seen_course_keys: set[str] = set()
    for course in data.courses.values():
        key = normalize_key(course.code)
        seen_course_keys.add(key)
        row = existing_courses.get(key)
        if row is None:
            row = TTCourse(
                term_id=term.id,
                code=course.code,
                name=course.name,
                credits=course.credits,
                import_batch_id=import_batch_id,
            )
            db.add(row)
            existing_courses[key] = row
        else:
            row.name = course.name
            row.credits = course.credits
            row.import_batch_id = import_batch_id
        counts["courses"] += 1

    # 5. Teachers
    res_map: dict[str, dict[str, Any]] = {
        str(k).strip().casefold(): v for k, v in (lecturer_resolutions or {}).items()
    }
    existing_teachers = {
        normalize_key(t.name): t
        for t in db.scalars(select(TTTeacher).where(TTTeacher.term_id == term.id))
    }
    seen_teacher_keys: set[str] = set()
    for teacher in data.teachers.values():
        key = normalize_key(teacher.name)
        seen_teacher_keys.add(key)
        row = existing_teachers.get(key)
        wb_staff_id = (getattr(teacher, "staff_id", "") or "").strip() or None
        t_staff_id = wb_staff_id or (row.staff_id if row is not None else None)
        res = res_map.get(teacher.name.strip().casefold())
        campus_lec: TTCampusLecturer | None = None
        if res is not None:
            action = str(res.get("action") or "").strip()
            if action == "link":
                cid = res.get("campus_lecturer_id")
                if cid is not None:
                    campus_lec = db.get(TTCampusLecturer, int(cid))
            elif action == "create_new":
                campus_lec = create_new_campus_lecturer(
                    db, name=teacher.name, title=teacher.title, staff_id=t_staff_id
                )
        if campus_lec is None:
            campus_lec = get_or_create_campus_lecturer_exact(
                db, name=teacher.name, title=teacher.title, staff_id=t_staff_id
            )
        if row is None:
            row = TTTeacher(
                term_id=term.id,
                staff_id=wb_staff_id,
                name=teacher.name,
                title=teacher.title,
                available_days=list(teacher.available_days),
                available_from_minute=teacher.available_from,
                available_to_minute=teacher.available_to,
                max_minutes_per_day=teacher.max_minutes_per_day,
                max_minutes_per_week=teacher.max_minutes_per_week,
                campus_lecturer_id=campus_lec.id,
                import_batch_id=import_batch_id,
            )
            db.add(row)
            existing_teachers[key] = row
        else:
            row.title = teacher.title
            row.available_days = list(teacher.available_days)
            row.available_from_minute = teacher.available_from
            row.available_to_minute = teacher.available_to
            row.max_minutes_per_day = teacher.max_minutes_per_day
            row.max_minutes_per_week = teacher.max_minutes_per_week
            if wb_staff_id:
                row.staff_id = wb_staff_id
            row.campus_lecturer_id = campus_lec.id
            row.import_batch_id = import_batch_id
        counts["teachers"] += 1
    db.flush()

    # 6. Offerings
    existing_offerings = {
        normalize_key(o.code): o
        for o in db.scalars(select(TTOffering).where(TTOffering.term_id == term.id))
    }
    seen_offering_keys: set[str] = set()
    for sess in data.sessions:
        key = normalize_key(sess.code)
        seen_offering_keys.add(key)
        course = existing_courses[normalize_key(sess.course_code)]
        sec_objs = [existing_sections[normalize_key(sc)] for sc in sess.section_codes]
        tch_objs = [existing_teachers[normalize_key(tn)] for tn in sess.teachers]
        is_lab_val = sess.session_type.casefold() in {"lab", "prac", "practical"}
        roles_dict = {name: role for name, role in (sess.teacher_roles or ())}
        parallel_key_val = (sess.parallel_lab_key or "").strip() or None
        attends_val = bool(sess.instructor_attends_lab)
        row = existing_offerings.get(key)
        if row is None:
            row = TTOffering(
                term_id=term.id,
                course_id=course.id,
                code=sess.code,
                name=sess.name,
                session_type=sess.session_type,
                is_lab=is_lab_val,
                weekly_frequency=sess.weekly_frequency,
                consecutive_periods=sess.consecutive_periods,
                scope=sess.scope,
                group_code=sess.group,
                min_capacity=sess.min_capacity,
                required_room_type=sess.required_room_type,
                required_features=list(sess.required_features),
                pair_key=sess.pair_key or "",
                parallel_lab_key=parallel_key_val,
                teacher_roles=roles_dict,
                instructor_attends_lab=attends_val,
                import_batch_id=import_batch_id,
            )
            row.sections = sec_objs
            row.teachers = tch_objs
            db.add(row)
        else:
            row.course_id = course.id
            row.name = sess.name
            row.session_type = sess.session_type
            row.is_lab = is_lab_val
            row.weekly_frequency = sess.weekly_frequency
            row.consecutive_periods = sess.consecutive_periods
            row.scope = sess.scope
            row.group_code = sess.group
            row.min_capacity = sess.min_capacity
            row.required_room_type = sess.required_room_type
            row.required_features = list(sess.required_features)
            row.pair_key = sess.pair_key or ""
            row.parallel_lab_key = parallel_key_val
            row.teacher_roles = roles_dict
            row.instructor_attends_lab = attends_val
            row.sections = sec_objs
            row.teachers = tch_objs
            row.import_batch_id = import_batch_id
        counts["offerings"] += 1

    if allow_delete:
        for key, off in existing_offerings.items():
            if key not in seen_offering_keys:
                db.delete(off)
                counts["deleted"] += 1

    db.flush()
    return counts


class TimetableWorkbookImporter:
    """Full 7-sheet BDU timetable workbook importer registered with ``core.imports``."""

    kind = "timetable_workbook"
    allowed_roles = TIMETABLE_IMPORT_ROLES

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        if not filename.strip().lower().endswith(".xlsx"):
            raise ValueError("Only .xlsx Excel workbooks are accepted.")
        result = read_workbook(BytesIO(file_bytes))
        if not result.ok or result.data is None:
            return [
                {
                    "_row": issue.row or 1,
                    "_error": True,
                    "sheet": issue.sheet,
                    "column": issue.column,
                    "message": issue.message,
                }
                for issue in result.errors
            ]
        # Serialize workbook payload cleanly into one validated bundle row
        return [
            {
                "_row": 2,
                "_error": False,
                "title": result.data.settings.title,
                "workbook_b64": file_bytes.hex(),
                "summary": {
                    "sections": len(result.data.sections),
                    "courses": len(result.data.courses),
                    "teachers": len(result.data.teachers),
                    "rooms": len(result.data.rooms),
                    "sessions": len(result.data.sessions),
                },
            }
        ]

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        if row.get("_error"):
            sheet = row.get("sheet") or ""
            col = row.get("column") or ""
            label = f"{sheet}.{col}" if sheet and col else (sheet or col or "workbook")
            return [ImportIssue(row=int(row.get("_row", 1)), column=label, message=str(row.get("message", "")))]
        return []

    def apply(
        self,
        db: Session,
        rows: list[dict[str, Any]],
        batch: ImportBatch,
        *,
        allow_delete: bool = False,
    ) -> dict[str, int]:
        if not rows:
            return {"offerings": 0, "courses": 0, "teachers": 0, "rooms": 0, "sections": 0}
        raw = bytes.fromhex(rows[0]["workbook_b64"])
        parsed = read_workbook(BytesIO(raw))
        if not parsed.ok or parsed.data is None:
            raise ValueError("Workbook failed validation during commit.")
        term = _ensure_term(db, parsed.data.settings.title)
        return upsert_import_data_into_term(
            db,
            term,
            parsed.data,
            import_batch_id=batch.id,
            allow_delete=allow_delete,
            provided_settings_keys=parsed.provided_settings_keys,
        )


def _read_single_sheet(file_bytes: bytes, required_cols: tuple[str, ...]) -> list[dict[str, Any]]:
    wb = load_workbook(BytesIO(file_bytes), data_only=True)
    ws = wb.active
    raw = [list(r) for r in ws.iter_rows(values_only=True)]
    if not raw:
        return []
    headers = [normalize_key(str(c or "")).replace(" ", "_") for c in raw[0]]
    missing = [c for c in required_cols if c not in headers]
    if missing:
        raise ValueError(f"Required column(s) missing: {', '.join(missing)}.")
    rows: list[dict[str, Any]] = []
    for row_num, values in enumerate(raw[1:], start=2):
        if not any(v is not None and str(v).strip() != "" for v in values):
            continue
        item: dict[str, Any] = {"_row": row_num}
        for idx, h in enumerate(headers):
            if h:
                item[h] = values[idx] if idx < len(values) else None
        rows.append(item)
    return rows


class TimetableCoursesImporter:
    kind = "timetable_courses"
    allowed_roles = TIMETABLE_IMPORT_ROLES

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        del filename
        return _read_single_sheet(file_bytes, ("code", "name"))

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        r = int(row.get("_row", 0))
        issues: list[ImportIssue] = []
        code = str(row.get("code") or "").strip()
        name = str(row.get("name") or "").strip()
        if not code:
            issues.append(ImportIssue(r, "code", "'code' is required."))
        if not name:
            issues.append(ImportIssue(r, "name", "'name' is required."))
        credits_raw = row.get("credits")
        if credits_raw is not None and str(credits_raw).strip() != "":
            try:
                val = int(float(str(credits_raw).strip()))
                if val <= 0:
                    raise ValueError
                row["credits"] = val
            except ValueError:
                issues.append(ImportIssue(r, "credits", "'credits' must be a positive integer."))
        else:
            row["credits"] = None
        row["code"] = code
        row["name"] = name
        return issues

    def row_key(self, row: dict[str, Any]) -> str | None:
        return normalize_key(row["code"]) if row.get("code") else None

    def apply(
        self, db: Session, rows: list[dict[str, Any]], batch: ImportBatch, *, allow_delete: bool = False
    ) -> dict[str, int]:
        term = _ensure_term(db, str(rows[0].get("term") or "Default Term") if rows else "Default Term")
        existing = {
            normalize_key(c.code): c
            for c in db.scalars(select(TTCourse).where(TTCourse.term_id == term.id))
        }
        created = updated = deleted = 0
        seen: set[str] = set()
        for row in rows:
            k = normalize_key(row["code"])
            seen.add(k)
            obj = existing.get(k)
            if obj is None:
                db.add(
                    TTCourse(
                        term_id=term.id,
                        code=row["code"],
                        name=row["name"],
                        credits=row["credits"],
                        import_batch_id=batch.id,
                    )
                )
                created += 1
            else:
                obj.name = row["name"]
                obj.credits = row["credits"]
                obj.import_batch_id = batch.id
                updated += 1
        if allow_delete:
            for k, obj in existing.items():
                if k not in seen:
                    db.delete(obj)
                    deleted += 1
        db.flush()
        return {"created": created, "updated": updated, "deleted": deleted}


class TimetableTeachersImporter:
    kind = "timetable_teachers"
    allowed_roles = TIMETABLE_IMPORT_ROLES

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        del filename
        return _read_single_sheet(file_bytes, ("name",))

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        r = int(row.get("_row", 0))
        name = str(row.get("name") or "").strip()
        if not name:
            return [ImportIssue(r, "name", "'name' is required.")]
        row["name"] = name
        row["title"] = str(row.get("title") or "").strip()
        sid = str(row.get("staff_id") or "").strip()
        row["staff_id"] = sid or None
        return []

    def row_key(self, row: dict[str, Any]) -> str | None:
        return normalize_key(row["staff_id"] or row["name"])

    def apply(
        self, db: Session, rows: list[dict[str, Any]], batch: ImportBatch, *, allow_delete: bool = False
    ) -> dict[str, int]:
        term = _ensure_term(db, str(rows[0].get("term") or "Default Term") if rows else "Default Term")
        by_name = {
            normalize_key(t.name): t
            for t in db.scalars(select(TTTeacher).where(TTTeacher.term_id == term.id))
        }
        by_staff = {
            normalize_key(t.staff_id): t for t in by_name.values() if t.staff_id
        }
        created = updated = deleted = 0
        seen_ids: set[int] = set()
        for row in rows:
            obj = (
                by_staff.get(normalize_key(row["staff_id"])) if row.get("staff_id") else None
            ) or by_name.get(normalize_key(row["name"]))
            campus_lec = get_or_create_campus_lecturer_exact(
                db, name=row["name"], title=row["title"], staff_id=row.get("staff_id")
            )
            if obj is None:
                obj = TTTeacher(
                    term_id=term.id,
                    staff_id=row.get("staff_id"),
                    name=row["name"],
                    title=row["title"],
                    available_days=[1, 2, 3, 4, 5],
                    campus_lecturer_id=campus_lec.id,
                    import_batch_id=batch.id,
                )
                db.add(obj)
                db.flush()
                created += 1
            else:
                obj.name = row["name"]
                obj.title = row["title"]
                if row.get("staff_id"):
                    obj.staff_id = row["staff_id"]
                obj.campus_lecturer_id = campus_lec.id
                obj.import_batch_id = batch.id
                updated += 1
            seen_ids.add(obj.id)
        if allow_delete:
            for obj in by_name.values():
                if obj.id not in seen_ids:
                    db.delete(obj)
                    deleted += 1
        db.flush()
        return {"created": created, "updated": updated, "deleted": deleted}


class TimetableRoomsImporter:
    kind = "timetable_rooms"
    allowed_roles = TIMETABLE_IMPORT_ROLES

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        del filename
        return _read_single_sheet(file_bytes, ("code", "capacity", "room_type"))

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        r = int(row.get("_row", 0))
        issues: list[ImportIssue] = []
        code = str(row.get("code") or "").strip()
        room_type = str(row.get("room_type") or "").strip()
        if not code:
            issues.append(ImportIssue(r, "code", "'code' is required."))
        if not room_type:
            issues.append(ImportIssue(r, "room_type", "'room_type' is required."))
        try:
            cap = int(float(str(row.get("capacity")).strip()))
            if cap <= 0:
                raise ValueError
            row["capacity"] = cap
        except (TypeError, ValueError):
            issues.append(ImportIssue(r, "capacity", "'capacity' must be a positive integer."))
        row["code"] = code
        row["room_type"] = room_type
        row["building"] = str(row.get("building") or "").strip()
        feats = [p.strip() for p in str(row.get("features") or "").split(",") if p.strip()]
        row["features"] = feats
        extra_types = [p.strip() for p in str(row.get("room_types") or "").split(",") if p.strip()]
        merged_types: list[str] = []
        seen_t: set[str] = set()
        for rt in [room_type, *extra_types]:
            if rt and rt.casefold() not in seen_t:
                seen_t.add(rt.casefold())
                merged_types.append(rt)
        row["room_types"] = merged_types
        return issues

    def row_key(self, row: dict[str, Any]) -> str | None:
        return normalize_key(row["code"]) if row.get("code") else None

    def apply(
        self, db: Session, rows: list[dict[str, Any]], batch: ImportBatch, *, allow_delete: bool = False
    ) -> dict[str, int]:
        term = _ensure_term(db, str(rows[0].get("term") or "Default Term") if rows else "Default Term")
        existing = {
            normalize_key(r.code): r
            for r in db.scalars(select(TTRoom).where(TTRoom.term_id == term.id))
        }
        created = updated = deleted = 0
        seen: set[str] = set()
        for row in rows:
            k = normalize_key(row["code"])
            seen.add(k)
            is_lab = any("lab" in rt.casefold() for rt in row["room_types"])
            has_proj = any(f.casefold() == "projector" for f in row["features"])
            obj = existing.get(k)
            campus_room = get_or_create_campus_room(
                db,
                code=row["code"],
                building=row["building"],
                capacity=row["capacity"],
                room_type=row["room_type"],
                room_types=row["room_types"],
                features=row["features"],
            )
            if obj is None:
                db.add(
                    TTRoom(
                        term_id=term.id,
                        code=row["code"],
                        building=row["building"],
                        capacity=row["capacity"],
                        room_type=row["room_type"],
                        room_types=row["room_types"],
                        is_lab=is_lab,
                        has_projector=has_proj,
                        features=row["features"],
                        campus_room_id=campus_room.id,
                        import_batch_id=batch.id,
                    )
                )
                created += 1
            else:
                obj.building = row["building"]
                obj.capacity = row["capacity"]
                obj.room_type = row["room_type"]
                obj.is_lab = is_lab
                obj.has_projector = has_proj
                obj.features = row["features"]
                obj.campus_room_id = campus_room.id
                obj.import_batch_id = batch.id
                updated += 1
        if allow_delete:
            for k, obj in existing.items():
                if k not in seen:
                    db.delete(obj)
                    deleted += 1
        db.flush()
        return {"created": created, "updated": updated, "deleted": deleted}


class TimetableExamWorkbookImporter:
    """Core-registered exam workbook importer (allowed roles: timetable_officer, admin)."""

    kind = "timetable_exam_workbook"
    allowed_roles = TIMETABLE_IMPORT_ROLES

    def parse(self, file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        del filename
        return [{"_row": 2, "workbook_hex": file_bytes.hex()}]

    def validate(self, row: dict[str, Any]) -> list[ImportIssue]:
        if not row.get("workbook_hex"):
            return [ImportIssue(row=1, column="file", message="Empty workbook payload.")]
        return []

    def row_key(self, row: dict[str, Any]) -> str | None:
        del row
        return "exam_workbook"

    def apply(
        self,
        db: Session,
        rows: list[dict[str, Any]],
        batch: ImportBatch,
        *,
        allow_delete: bool = False,
    ) -> dict[str, int]:
        from .exam_importer import read_exam_workbook, upsert_exam_workbook_into_term

        if not rows:
            return {"days": 0, "slots": 0, "exams": 0, "invigilators": 0, "deleted": 0}
        raw = bytes.fromhex(rows[0]["workbook_hex"])
        term = _ensure_term(db, "Default Term")
        term_sections = list(db.scalars(select(TTSection).where(TTSection.term_id == term.id)))
        term_rooms = list(db.scalars(select(TTRoom).where(TTRoom.term_id == term.id)))
        parsed = read_exam_workbook(
            raw,
            term_sections=term_sections,
            term_rooms=term_rooms,
            term_settings=term.default_settings,
        )
        if not parsed.ok:
            raise ValueError("Exam workbook failed validation during commit.")
        res = upsert_exam_workbook_into_term(
            db, term, parsed, import_batch_id=batch.id, allow_delete=allow_delete
        )
        return {k: int(v) for k, v in res.items() if isinstance(v, int)}


def register_timetable_importers() -> None:
    register_importer(TimetableWorkbookImporter())
    register_importer(TimetableCoursesImporter())
    register_importer(TimetableTeachersImporter())
    register_importer(TimetableRoomsImporter())
    register_importer(TimetableExamWorkbookImporter())


register_timetable_importers()

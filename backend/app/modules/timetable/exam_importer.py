"""Exam Excel template, preview-then-commit importer, offerings deriver, and BDU flat-sheet validator (Stage E3)."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time
from io import BytesIO
import math
import re
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .display import rule_label
from .engine.ethiopian import (
    EthiopianDate,
    format_ethiopian_clock,
    format_ethiopian_short,
    parse_ethiopian_clock,
    parse_ethiopian_date,
    parse_western_clock,
    try_parse_ethiopian_date,
)
from .engine.exam import (
    ExamImportData,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    validate_exams,
)
from .engine.keys import normalize_key
from .engine.models import Issue
from .models import (
    TTExam,
    TTExamInvigilator,
    TTExamPlacement,
    TTExamSlot,
    TTOffering,
    TTRoom,
    TTSection,
    TTTerm,
    TTVersion,
)

EXAM_SHEET_COLUMNS: dict[str, tuple[str, ...]] = {
    "ExamSettings": ("key", "value"),
    "ExamSlots": ("code", "label", "start_time", "duration_minutes"),
    "ExamDays": ("date",),
    "Exams": (
        "department",
        "year",
        "section",
        "course_code",
        "course_title",
        "common_group",
        "allowed_slots",
        "min_capacity",
        "invigilators",
    ),
}

_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_HEADER_FONT = Font(bold=True, color="FFFFFF")

_BOOL_TRUE = {"yes", "true", "1", "y"}
_BOOL_FALSE = {"no", "false", "0", "n"}


def _clean(val: object) -> str:
    if val is None:
        return ""
    return " ".join(str(val).strip().split())


def _split_csv(val: object) -> list[str]:
    if val is None:
        return []
    return [p.strip() for p in str(val).split(",") if p.strip()]


def _as_int(val: object) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if val.is_integer() else None
    s = str(val).strip()
    if not s:
        return None
    if re.fullmatch(r"[+-]?\d+", s):
        return int(s)
    try:
        f = float(s)
        return int(f) if f.is_integer() else None
    except ValueError:
        return None


def _as_float(val: object) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_clock_cell(val: object, *, use_ethiopian: bool) -> tuple[int | None, str | None]:
    """Parse an Excel time cell or H:MM string -> ``(minutes_since_midnight, warning)``."""
    if val is None:
        return None, None
    if isinstance(val, datetime):
        val = val.time()
    if isinstance(val, dt_time):
        text = f"{val.hour}:{val.minute:02d}"
        if use_ethiopian and 1 <= val.hour <= 12:
            return parse_ethiopian_clock(text), None
        if not use_ethiopian:
            return val.hour * 60 + val.minute, None
        # Hour > 12 in Excel time while Ethiopian clock expected -> treat as Western with warning
        return (
            val.hour * 60 + val.minute,
            f"Time '{text}' looks like 24-hour Western clock while Ethiopian clock is enabled.",
        )
    if isinstance(val, float) and 0 <= val < 1:
        total_min = int(round(val * 24 * 60)) % (24 * 60)
        h, m = divmod(total_min, 60)
        text = f"{h}:{m:02d}"
        if use_ethiopian and 1 <= h <= 12:
            return parse_ethiopian_clock(text), None
        return total_min, (
            f"Time '{text}' looks like 24-hour Western clock while Ethiopian clock is enabled."
            if use_ethiopian
            else None
        )
    raw = _clean(val)
    if not raw:
        return None, None
    if use_ethiopian:
        try:
            return parse_ethiopian_clock(raw), None
        except ValueError:
            # Check if it's a valid Western 24-hour time (ambiguous)
            try:
                mins = parse_western_clock(raw)
                return (
                    mins,
                    f"Ambiguous time '{raw}': interpreted as 24-hour Western clock (expected Ethiopian 1:00–12:59).",
                )
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
    return parse_western_clock(raw), None


# ------------------------------------------------------------------ template


def exam_template_bytes() -> bytes:
    """Build a blank, valid 4-sheet Exam Excel template (.xlsx)."""
    wb = Workbook()

    # 1. ExamSettings
    ws_set = wb.active
    ws_set.title = "ExamSettings"
    ws_set.append(["key", "value"])
    for key, val in [
        ("exam_duration_minutes", 180),
        ("w_exam_room_stability", 30),
        ("min_rest_days", 0),
        ("min_rest_days_hard", "no"),
        ("seating_ratio", 1.0),
        ("allow_shared_room", "no"),
        ("use_ethiopian_clock", "yes"),
    ]:
        ws_set.append([key, val])

    # 2. ExamSlots
    ws_slots = wb.create_sheet("ExamSlots")
    ws_slots.append(["code", "label", "start_time", "duration_minutes", "sort_order"])
    for row in [
        ("AM", "Morning (2:30-5:30 EC)", "2:30", 180, 0),
        ("PM", "Afternoon (8:00-11:00 EC)", "8:00", 180, 1),
    ]:
        ws_slots.append(list(row))
    for r in range(2, ws_slots.max_row + 1):
        ws_slots.cell(r, 3).number_format = "@"

    # 3. ExamDays
    ws_days = wb.create_sheet("ExamDays")
    ws_days.append(["date", "label"])
    for d in ["7/3/2019", "8/3/2019", "9/3/2019", "10/3/2019", "11/3/2019"]:
        ws_days.append([d, ""])
    for r in range(2, ws_days.max_row + 1):
        c = ws_days.cell(r, 1)
        c.data_type = "s"
        c.number_format = "@"

    # 4. Exams
    ws_ex = wb.create_sheet("Exams")
    ws_ex.append(
        [
            "department",
            "year",
            "section",
            "course_code",
            "course_title",
            "common_group",
            "allowed_slots",
            "min_capacity",
            "invigilators",
        ]
    )
    for row in [
        ("Computing", 3, "SE-3A", "SE301", "Database Systems", "CMN-SE301", "AM", 0, "Invigilator 1"),
        ("Computing", 3, "CS-3A", "SE301", "Database Systems", "CMN-SE301", "AM", 0, "Invigilator 2"),
        ("Computing", 3, "SE-3A", "SE302", "Operating Systems", "", "AM", 0, ""),
    ]:
        ws_ex.append(list(row))

    for ws in wb.worksheets:
        for col_idx in range(1, ws.max_column + 1):
            cell = ws.cell(1, col_idx)
            cell.fill = _HEADER_FILL
            cell.font = _HEADER_FONT
            ws.column_dimensions[get_column_letter(col_idx)].width = 20

    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# ------------------------------------------------------------------ 4-sheet workbook reader


@dataclass
class ParsedExamWorkbook:
    ok: bool
    errors: list[Issue]
    warnings: list[Issue]
    settings_updates: dict[str, Any]
    exam_days: list[str]
    slots: list[dict[str, Any]]
    invigilators: list[dict[str, Any]]
    exams: list[dict[str, Any]]
    counts: dict[str, int]


def _resolve_section_code(
    raw_dept: str,
    raw_year: int | None,
    raw_sec: str,
    sections_by_code: dict[str, TTSection],
    sections_by_tuple: dict[tuple[str, int, str], TTSection],
) -> TTSection | None:
    if raw_sec:
        direct = sections_by_code.get(normalize_key(raw_sec))
        if direct is not None:
            return direct
    if raw_dept and raw_year is not None:
        # Try Dept-YearSec patterns and tuple lookup
        for candidate in (
            f"{raw_dept}-{raw_year}{raw_sec}",
            f"{raw_dept} {raw_year} {raw_sec}".strip(),
            f"{raw_dept}-{raw_year}",
        ):
            hit = sections_by_code.get(normalize_key(candidate))
            if hit is not None:
                return hit
        hit = sections_by_tuple.get((normalize_key(raw_dept), raw_year, normalize_key(raw_sec)))
        if hit is not None:
            return hit
    return None


def _build_section_indexes(
    term_sections: list[TTSection],
) -> tuple[dict[str, TTSection], dict[tuple[str, int, str], TTSection]]:
    by_code: dict[str, TTSection] = {}
    by_tuple: dict[tuple[str, int, str], TTSection] = {}
    for s in term_sections:
        by_code[normalize_key(s.code)] = s
        if s.display_name:
            by_code.setdefault(normalize_key(s.display_name), s)
        dept_name = s.department.name if s.department else s.program
        dept_code = s.department.code if s.department else ""
        # Extract trailing letter/group suffix if present (e.g. CS-2A -> A, CYBER-2G1 -> G-1)
        m = re.search(r"([A-Za-z]|G-?[12])$", s.code.strip())
        suffix = normalize_key(m.group(1)) if m else ""
        for dk in {normalize_key(dept_name), normalize_key(dept_code), normalize_key(s.program)}:
            if dk:
                by_tuple.setdefault((dk, s.year, suffix), s)
                by_tuple.setdefault((dk, s.year, normalize_key(s.code)), s)
    return by_code, by_tuple


def read_exam_workbook(
    raw: bytes,
    *,
    term_sections: list[TTSection],
    term_rooms: list[TTRoom],
    term_settings: dict[str, Any] | None = None,
) -> ParsedExamWorkbook:
    """Parse and validate a 4-sheet Exam Excel workbook."""
    errors: list[Issue] = []
    warnings: list[Issue] = []
    settings_updates: dict[str, Any] = {}
    exam_days: list[str] = []
    slots: list[dict[str, Any]] = []
    invig_names: dict[str, str] = {}
    exams: list[dict[str, Any]] = []

    try:
        wb = load_workbook(BytesIO(raw), data_only=True)
    except Exception as exc:  # noqa: BLE001
        errors.append(Issue("Workbook", 0, "", f"Could not open Excel file: {exc}"))
        return ParsedExamWorkbook(
            ok=False,
            errors=errors,
            warnings=warnings,
            settings_updates={},
            exam_days=[],
            slots=[],
            invigilators=[],
            exams=[],
            counts={"errors": len(errors), "warnings": 0, "days": 0, "slots": 0, "exams": 0, "invigilators": 0},
        )

    try:
        sheet_map = {normalize_key(name): name for name in wb.sheetnames}
        missing_sheets = [s for s in EXAM_SHEET_COLUMNS if normalize_key(s) not in sheet_map]
        for s in missing_sheets:
            errors.append(Issue(s, 0, "", f"Required sheet '{s}' is missing."))
        if missing_sheets:
            return ParsedExamWorkbook(
                ok=False,
                errors=errors,
                warnings=warnings,
                settings_updates={},
                exam_days=[],
                slots=[],
                invigilators=[],
                exams=[],
                counts={"errors": len(errors), "warnings": 0, "days": 0, "slots": 0, "exams": 0, "invigilators": 0},
            )

        def _sheet_rows(canonical: str) -> tuple[dict[str, int], list[tuple[int, tuple[object, ...]]]]:
            ws = wb[sheet_map[normalize_key(canonical)]]
            all_rows = list(ws.iter_rows(values_only=True))
            if not all_rows:
                for col in EXAM_SHEET_COLUMNS[canonical]:
                    errors.append(Issue(canonical, 1, col, f"Required column '{col}' is missing."))
                return {}, []
            hdrs: dict[str, int] = {}
            for idx, cell in enumerate(all_rows[0]):
                k = normalize_key(_clean(cell)).replace(" ", "_")
                if k:
                    hdrs[k] = idx
            for col in EXAM_SHEET_COLUMNS[canonical]:
                if normalize_key(col).replace(" ", "_") not in hdrs:
                    errors.append(Issue(canonical, 1, col, f"Required column '{col}' is missing from '{canonical}'."))
            body = [
                (r_num, row)
                for r_num, row in enumerate(all_rows[1:], start=2)
                if any(_clean(c) != "" for c in row)
            ]
            return hdrs, body

        def _cell(row: tuple[object, ...], hdrs: dict[str, int], col: str) -> object:
            idx = hdrs.get(col)
            if idx is None or idx >= len(row):
                return None
            return row[idx]

        # 1. ExamSettings
        h_set, r_set = _sheet_rows("ExamSettings")
        for r_num, row in r_set:
            key = normalize_key(_clean(_cell(row, h_set, "key"))).replace(" ", "_")
            val = _cell(row, h_set, "value")
            if not key:
                continue
            if key == "exam_duration_minutes":
                v = _as_int(val)
                if v is None or not (30 <= v <= 360):
                    errors.append(Issue("ExamSettings", r_num, "value", "'exam_duration_minutes' must be 30–360."))
                else:
                    settings_updates[key] = v
            elif key == "w_exam_room_stability":
                v = _as_int(val)
                if v is None or not (0 <= v <= 1000):
                    errors.append(Issue("ExamSettings", r_num, "value", "'w_exam_room_stability' must be 0–1000."))
                else:
                    settings_updates[key] = v
            elif key == "min_rest_days":
                v = _as_int(val)
                if v is None or not (0 <= v <= 7):
                    errors.append(Issue("ExamSettings", r_num, "value", "'min_rest_days' must be 0–7."))
                else:
                    settings_updates[key] = v
            elif key == "seating_ratio":
                v = _as_float(val)
                if v is None or not (0.25 <= v <= 2.0):
                    errors.append(Issue("ExamSettings", r_num, "value", "'seating_ratio' must be 0.25–2.0."))
                else:
                    settings_updates[key] = v
            elif key in {"min_rest_days_hard", "allow_shared_room", "use_ethiopian_clock"}:
                txt = _clean(val).casefold()
                if txt in _BOOL_TRUE:
                    settings_updates[key] = True
                elif txt in _BOOL_FALSE:
                    settings_updates[key] = False
                else:
                    errors.append(Issue("ExamSettings", r_num, "value", f"'{key}' must be yes or no."))
            elif key != "title":
                warnings.append(Issue("ExamSettings", r_num, "key", f"Unknown exam setting '{key}' ignored."))

        use_eth_clock = bool(
            settings_updates.get(
                "use_ethiopian_clock",
                (term_settings or {}).get("use_ethiopian_clock", True),
            )
        )
        seating_ratio = float(
            settings_updates.get(
                "seating_ratio",
                (term_settings or {}).get("seating_ratio", 1.0),
            )
        )

        # 2. ExamSlots
        h_sl, r_sl = _sheet_rows("ExamSlots")
        seen_slots: set[str] = set()
        for idx, (r_num, row) in enumerate(r_sl):
            code = _clean(_cell(row, h_sl, "code"))
            label = _clean(_cell(row, h_sl, "label"))
            start_raw = _cell(row, h_sl, "start_time")
            dur_raw = _cell(row, h_sl, "duration_minutes")
            order_raw = _cell(row, h_sl, "sort_order")
            if not code:
                errors.append(Issue("ExamSlots", r_num, "code", "'code' is required."))
                continue
            k = normalize_key(code)
            if k in seen_slots:
                errors.append(Issue("ExamSlots", r_num, "code", f"Duplicate slot code '{code}'."))
                continue
            seen_slots.add(k)
            if not label:
                label = code
            start_min: int | None = None
            try:
                start_min, warn = _parse_clock_cell(start_raw, use_ethiopian=use_eth_clock)
                if warn:
                    warnings.append(Issue("ExamSlots", r_num, "start_time", warn))
            except ValueError as exc:
                errors.append(Issue("ExamSlots", r_num, "start_time", str(exc)))
            dur_val: int | None = None
            if _clean(dur_raw) != "":
                dur_val = _as_int(dur_raw)
                if dur_val is None or not (15 <= dur_val <= 480):
                    errors.append(
                        Issue("ExamSlots", r_num, "duration_minutes", "'duration_minutes' must be 15–480.")
                    )
            order_val = _as_int(order_raw)
            if order_val is None:
                order_val = idx
            slots.append(
                {
                    "code": code,
                    "label": label,
                    "start_minute": start_min,
                    "duration_minutes": dur_val,
                    "sort_order": order_val,
                }
            )
        if not slots and not errors:
            errors.append(Issue("ExamSlots", 0, "", "At least one exam slot is required."))

        # 3. ExamDays
        h_dy, r_dy = _sheet_rows("ExamDays")
        seen_days: set[str] = set()
        for r_num, row in r_dy:
            raw_d = _cell(row, h_dy, "date")
            if isinstance(raw_d, (datetime, date)):
                d_str = raw_d.strftime("%Y-%m-%d")
                errors.append(
                    Issue(
                        "ExamDays",
                        r_num,
                        "date",
                        f"Cell contains an Excel date ({d_str}) instead of Ethiopian text D/M/YYYY; day and month may be swapped.",
                    )
                )
                continue
            txt = _clean(raw_d)
            if not txt:
                continue
            if any(ch in txt for ch in ("/", "-")) and any(ch.isdigit() for ch in txt):
                try:
                    ed = parse_ethiopian_date(txt)
                    txt = format_ethiopian_short(ed)
                except ValueError as exc:
                    errors.append(Issue("ExamDays", r_num, "date", str(exc)))
                    continue
            dk = normalize_key(txt)
            if dk in seen_days:
                warnings.append(Issue("ExamDays", r_num, "date", f"Duplicate exam day '{txt}' ignored."))
                continue
            seen_days.add(dk)
            exam_days.append(txt)
        if not exam_days and not errors:
            errors.append(Issue("ExamDays", 0, "", "At least one exam day is required."))

        # 4. Exams
        h_ex, r_ex = _sheet_rows("Exams")
        by_code, by_tuple = _build_section_indexes(term_sections)
        max_room_cap = max((r.capacity for r in term_rooms), default=0)
        seen_exam_codes: set[str] = set()
        for idx, (r_num, row) in enumerate(r_ex, start=1):
            dept = _clean(_cell(row, h_ex, "department"))
            year_val = _as_int(_cell(row, h_ex, "year"))
            sec_raw = _clean(_cell(row, h_ex, "section"))
            course_code = _clean(_cell(row, h_ex, "course_code"))
            course_title = _clean(_cell(row, h_ex, "course_title"))
            common_group = _clean(_cell(row, h_ex, "common_group"))
            allowed_slots = _split_csv(_cell(row, h_ex, "allowed_slots"))
            min_cap_raw = _cell(row, h_ex, "min_capacity")
            invigs = _split_csv(_cell(row, h_ex, "invigilators"))

            if not course_code:
                errors.append(Issue("Exams", r_num, "course_code", "'course_code' is required."))
                continue
            if not course_title:
                course_title = course_code

            sec_obj = _resolve_section_code(dept, year_val, sec_raw, by_code, by_tuple)
            if sec_obj is None:
                errors.append(
                    Issue(
                        "Exams",
                        r_num,
                        "section",
                        f"Unknown section '{sec_raw or f'{dept} Y{year_val}'}' (import sections first).",
                    )
                )
                continue

            for sc in allowed_slots:
                if normalize_key(sc) not in seen_slots:
                    errors.append(
                        Issue(
                            "Exams",
                            r_num,
                            "allowed_slots",
                            f"Allowed slot '{sc}' is not defined in ExamSlots.",
                        )
                    )

            min_cap = 0
            if _clean(min_cap_raw) != "":
                parsed_cap = _as_int(min_cap_raw)
                if parsed_cap is None or parsed_cap < 0:
                    errors.append(Issue("Exams", r_num, "min_capacity", "'min_capacity' must be >= 0."))
                else:
                    min_cap = parsed_cap

            eff_cap = min_cap if min_cap > 0 else max(1, math.ceil(sec_obj.enrollment * seating_ratio))
            if max_room_cap > 0 and eff_cap > max_room_cap:
                warnings.append(
                    Issue(
                        "Exams",
                        r_num,
                        "min_capacity",
                        f"Required capacity {eff_cap} for {course_code} ({sec_obj.code}) exceeds largest room ({max_room_cap}).",
                    )
                )
            elif max_room_cap == 0:
                warnings.append(
                    Issue(
                        "Exams",
                        r_num,
                        "min_capacity",
                        "No rooms exist on this term yet; import rooms before generating.",
                    )
                )

            for iname in invigs:
                invig_names.setdefault(normalize_key(iname), iname)

            base_code = f"EX-{sec_obj.code}-{course_code}"
            ex_code = base_code
            suffix_n = 2
            while normalize_key(ex_code) in seen_exam_codes:
                ex_code = f"{base_code}-{suffix_n}"
                suffix_n += 1
            seen_exam_codes.add(normalize_key(ex_code))

            exams.append(
                {
                    "code": ex_code,
                    "course_code": course_code,
                    "course_name": course_title,
                    "section_codes": [sec_obj.code],
                    "common_group": common_group,
                    "allowed_slots": allowed_slots,
                    "min_capacity": min_cap,
                    "invigilators": invigs,
                }
            )

        invigilators = [{"name": name, "available_days": []} for name in sorted(invig_names.values())]
        ok = len(errors) == 0
        return ParsedExamWorkbook(
            ok=ok,
            errors=errors,
            warnings=warnings,
            settings_updates=settings_updates,
            exam_days=exam_days,
            slots=slots,
            invigilators=invigilators,
            exams=exams,
            counts={
                "errors": len(errors),
                "warnings": len(warnings),
                "days": len(exam_days),
                "slots": len(slots),
                "exams": len(exams),
                "invigilators": len(invigilators),
            },
        )
    finally:
        wb.close()


def upsert_exam_workbook_into_term(
    db: Session,
    term: TTTerm,
    parsed: ParsedExamWorkbook,
    *,
    import_batch_id: int | None = None,
    allow_delete: bool = False,
) -> dict[str, Any]:
    """Upsert parsed exam workbook into ``term`` (updates & adds; deletes only when ``allow_delete=True``)."""
    cfg = dict(term.default_settings or {})
    cfg.update(parsed.settings_updates)
    cfg["exam_days"] = list(parsed.exam_days)
    term.default_settings = cfg

    warnings: list[str] = []
    existing_slots = {
        normalize_key(s.code): s
        for s in db.scalars(select(TTExamSlot).where(TTExamSlot.term_id == term.id))
    }
    seen_slots: set[str] = set()
    for sl in parsed.slots:
        k = normalize_key(sl["code"])
        seen_slots.add(k)
        obj = existing_slots.get(k)
        if obj is None:
            obj = TTExamSlot(
                term_id=term.id,
                code=sl["code"],
                label=sl["label"],
                sort_order=sl["sort_order"],
                start_minute=sl["start_minute"],
                duration_minutes=sl["duration_minutes"],
            )
            db.add(obj)
            existing_slots[k] = obj
        else:
            obj.label = sl["label"]
            obj.sort_order = sl["sort_order"]
            obj.start_minute = sl["start_minute"]
            obj.duration_minutes = sl["duration_minutes"]

    existing_invigs = {
        normalize_key(i.name): i
        for i in db.scalars(select(TTExamInvigilator).where(TTExamInvigilator.term_id == term.id))
    }
    seen_invigs: set[str] = set()
    for inv in parsed.invigilators:
        k = normalize_key(inv["name"])
        seen_invigs.add(k)
        obj = existing_invigs.get(k)
        if obj is None:
            obj = TTExamInvigilator(
                term_id=term.id,
                name=inv["name"],
                available_days=list(inv.get("available_days") or []),
            )
            db.add(obj)
            existing_invigs[k] = obj
    db.flush()

    sections_by_code = {
        normalize_key(s.code): s
        for s in db.scalars(select(TTSection).where(TTSection.term_id == term.id))
    }
    existing_exams = {
        normalize_key(e.code): e
        for e in db.scalars(
            select(TTExam)
            .options(selectinload(TTExam.sections), selectinload(TTExam.invigilators))
            .where(TTExam.term_id == term.id)
        )
    }
    seen_exams: set[str] = set()
    for item in parsed.exams:
        k = normalize_key(item["code"])
        seen_exams.add(k)
        sec_objs = [sections_by_code[normalize_key(sc)] for sc in item["section_codes"] if normalize_key(sc) in sections_by_code]
        inv_objs = [existing_invigs[normalize_key(n)] for n in item["invigilators"] if normalize_key(n) in existing_invigs]
        allowed = item.get("allowed_slots") or None
        obj = existing_exams.get(k)
        if obj is None:
            obj = TTExam(
                term_id=term.id,
                code=item["code"],
                course_code=item["course_code"],
                course_name=item["course_name"],
                common_group=item.get("common_group") or "",
                min_capacity=int(item.get("min_capacity") or 0),
                allowed_slot_codes=allowed,
                import_batch_id=import_batch_id,
            )
            obj.sections = sec_objs
            obj.invigilators = inv_objs
            db.add(obj)
        else:
            obj.course_code = item["course_code"]
            obj.course_name = item["course_name"]
            obj.common_group = item.get("common_group") or ""
            obj.min_capacity = int(item.get("min_capacity") or 0)
            obj.allowed_slot_codes = allowed
            obj.import_batch_id = import_batch_id
            obj.sections = sec_objs
            obj.invigilators = inv_objs
    db.flush()

    deleted = 0
    if allow_delete:
        ref_exam_ids = set(
            db.scalars(
                select(TTExamPlacement.exam_id)
                .join(TTVersion, TTExamPlacement.version_id == TTVersion.id)
                .where(TTVersion.term_id == term.id)
            )
        )
        ref_slot_ids = set(
            db.scalars(
                select(TTExamPlacement.slot_id)
                .join(TTVersion, TTExamPlacement.version_id == TTVersion.id)
                .where(TTVersion.term_id == term.id)
            )
        )
        for k, ex_obj in list(existing_exams.items()):
            if k not in seen_exams:
                if ex_obj.id in ref_exam_ids:
                    warnings.append(f"Exam '{ex_obj.code}' kept because an existing version references it.")
                else:
                    db.delete(ex_obj)
                    deleted += 1
        for k, sl_obj in list(existing_slots.items()):
            if k not in seen_slots:
                if sl_obj.id in ref_slot_ids:
                    warnings.append(f"Slot '{sl_obj.code}' kept because an existing version references it.")
                else:
                    db.delete(sl_obj)
                    deleted += 1
    db.flush()
    return {
        "days": len(parsed.exam_days),
        "slots": len(parsed.slots),
        "exams": len(parsed.exams),
        "invigilators": len(parsed.invigilators),
        "deleted": deleted,
        "warnings": warnings,
    }


# ------------------------------------------------------------------ derive exams from class offerings


def derive_exams_from_offerings(db: Session, term: TTTerm) -> dict[str, Any]:
    """Derive one exam per (section, course) with a lecture offering, detecting common courses."""
    offerings = list(
        db.scalars(
            select(TTOffering)
            .options(
                selectinload(TTOffering.course),
                selectinload(TTOffering.sections).selectinload(TTSection.department),
            )
            .where(TTOffering.term_id == term.id)
            .order_by(TTOffering.id)
        )
    )
    seating_ratio = float((term.default_settings or {}).get("seating_ratio", 1.0))

    # Collect unique (section_code, course_code) pairs from lecture / lec_tut offerings
    pairs: dict[tuple[str, str], tuple[TTSection, str, str]] = {}
    sections_per_course: dict[str, set[str]] = defaultdict(set)
    for off in offerings:
        if off.session_type.casefold() not in {"lecture", "lec_tut"}:
            continue
        course_code = off.course.code if off.course else off.code
        course_name = off.course.name if off.course else off.name
        ck = normalize_key(course_code)
        for sec in off.sections:
            sk = normalize_key(sec.code)
            pairs.setdefault((sk, ck), (sec, course_code, course_name))
            sections_per_course[ck].add(sk)

    items: list[dict[str, Any]] = []
    common_groups_used: set[str] = set()
    for (_sk, ck), (sec, course_code, course_name) in sorted(
        pairs.items(), key=lambda kv: (kv[1][0].code, kv[1][1])
    ):
        is_common = len(sections_per_course[ck]) >= 2
        common_group = f"CMN-{course_code}" if is_common else ""
        if common_group:
            common_groups_used.add(common_group)
        min_cap = max(1, math.ceil(sec.enrollment * seating_ratio)) if sec.enrollment > 0 else 0
        items.append(
            {
                "code": f"EX-{sec.code}-{course_code}",
                "department": sec.department.name if sec.department else sec.program,
                "year": sec.year,
                "section_codes": [sec.code],
                "course_code": course_code,
                "course_name": course_name,
                "common_group": common_group,
                "min_capacity": min_cap,
                "allowed_slots": [],
                "invigilators": [],
            }
        )

    return {
        "term_id": term.id,
        "counts": {
            "exams": len(items),
            "sections": len({it["section_codes"][0] for it in items}),
            "common_groups": len(common_groups_used),
        },
        "exams": items,
    }


# ------------------------------------------------------------------ BDU flat-sheet schedule validator


def _normalize_sem(raw: object) -> tuple[str, str | None]:
    txt = _clean(raw)
    if not txt:
        return "", None
    if txt == "1":
        return "I", "Semester written as '1'; normalized to 'I'."
    if txt == "2":
        return "II", "Semester written as '2'; normalized to 'II'."
    return txt.upper(), None


def _build_merged_cell_map(ws) -> dict[tuple[int, int], tuple[object, bool]]:
    """Map every (row, col) inside a merged range to ``(top_left_value, is_merged_continuation)``."""
    merged_map: dict[tuple[int, int], tuple[object, bool]] = {}
    for rng in ws.merged_cells.ranges:
        top_val = ws.cell(rng.min_row, rng.min_col).value
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                merged_map[(r, c)] = (top_val, not (r == rng.min_row and c == rng.min_col))
    return merged_map


def analyze_bdu_flat_exam_sheet(
    raw: bytes,
    *,
    term_sections: list[TTSection],
    term_rooms: list[TTRoom],
    default_duration: int = 180,
    use_ethiopian_clock: bool = True,
) -> dict[str, Any]:
    """Parse a BDU flat mid-exam schedule sheet, detect quirks/typos/swapped dates, and validate clashes."""
    issues: list[dict[str, Any]] = []

    def add_issue(severity: str, row: int, column: str, kind: str, message: str) -> None:
        issues.append(
            {
                "severity": severity,
                "row": row,
                "column": column,
                "kind": kind,
                "rule_label": rule_label(kind) if kind in _KNOWN_RULE_LABELS else kind.replace("_", " ").capitalize(),
                "message": message,
            }
        )

    try:
        wb = load_workbook(BytesIO(raw), data_only=True)
    except Exception as exc:  # noqa: BLE001
        add_issue("error", 0, "", "workbook_error", f"Could not open Excel file: {exc}")
        return {
            "ok": False,
            "rows_parsed": 0,
            "issues": issues,
            "violations": [],
            "suggested_sections": [],
            "suggested_rooms": [],
            "exam_data": None,
            "placements": (),
        }

    try:
        # Locate the sheet & header row containing Department + Course Code + Date + Time + Room
        target_ws = None
        header_row_idx = None
        col_map: dict[str, int] = {}

        def _match_header(row_vals: tuple[object, ...]) -> dict[str, int] | None:
            found: dict[str, int] = {}
            aliases = {
                "department": "department",
                "dept": "department",
                "year": "year",
                "sem": "sem",
                "sem.": "sem",
                "semester": "sem",
                "sec": "sec",
                "section": "sec",
                "course code": "course_code",
                "course_code": "course_code",
                "course title": "course_title",
                "course_title": "course_title",
                "course name": "course_title",
                "date": "date",
                "time": "time",
                "room": "room",
            }
            for c_idx, v in enumerate(row_vals, start=1):
                k = normalize_key(_clean(v))
                if k in aliases:
                    found[aliases[k]] = c_idx
            required = {"department", "year", "course_code", "date", "time", "room"}
            return found if required.issubset(found.keys()) else None

        for ws in wb.worksheets:
            for r_idx in range(1, min(10, ws.max_row + 1)):
                vals = tuple(ws.cell(r_idx, c).value for c in range(1, ws.max_column + 1))
                matched = _match_header(vals)
                if matched is not None:
                    target_ws = ws
                    header_row_idx = r_idx
                    col_map = matched
                    break
            if target_ws is not None:
                break

        if target_ws is None or header_row_idx is None:
            add_issue(
                "error",
                1,
                "",
                "missing_headers",
                "Could not find BDU exam header row (expected Department, Year, Sem., Sec, Course Code, Course Title, Date, Time, Room).",
            )
            return {
                "ok": False,
                "rows_parsed": 0,
                "issues": issues,
                "violations": [],
                "suggested_sections": [],
                "suggested_rooms": [],
                "exam_data": None,
                "placements": (),
            }

        merged_map = _build_merged_cell_map(target_ws)

        def _val(r: int, key: str) -> object:
            c = col_map.get(key)
            if c is None:
                return None
            if (r, c) in merged_map:
                return merged_map[(r, c)][0]
            return target_ws.cell(r, c).value

        by_sec_code, by_sec_tuple = _build_section_indexes(term_sections)
        rooms_by_key = {normalize_key(r.code): r for r in term_rooms}

        parsed_rows: list[dict[str, Any]] = []
        valid_months: Counter[int] = Counter()
        suggested_sections: dict[str, dict[str, Any]] = {}
        suggested_rooms: dict[str, dict[str, Any]] = {}

        for r in range(header_row_idx + 1, target_ws.max_row + 1):
            course_code = _clean(_val(r, "course_code"))
            course_title = _clean(_val(r, "course_title"))
            raw_date = _val(r, "date")
            raw_time = _val(r, "time")
            room_raw = _clean(_val(r, "room"))
            if not any([course_code, course_title, _clean(raw_date), _clean(raw_time), room_raw]):
                continue

            dept = _clean(_val(r, "department"))
            year_val = _as_int(_val(r, "year"))
            sem_val, sem_warn = _normalize_sem(_val(r, "sem"))
            sec_raw = _clean(_val(r, "sec"))

            if not dept:
                add_issue("error", r, "Department", "missing_department", f"Row {r}: missing Department.")
            if year_val is None:
                add_issue("warning", r, "Year", "missing_year", f"Row {r}: Year is blank (merged block missing Year).")
            if sem_warn and not (col_map.get("sem") and merged_map.get((r, col_map["sem"]), (None, False))[1]):
                add_issue("warning", r, "Sem.", "semester_format", f"Row {r}: {sem_warn}")

            # Resolve or suggest section
            sec_obj = _resolve_section_code(dept, year_val, sec_raw, by_sec_code, by_sec_tuple)
            if sec_obj is not None:
                sec_code = sec_obj.code
                sec_display = sec_obj.display_name or sec_obj.code
                sec_enroll = sec_obj.enrollment
            else:
                # Synthetic canonical section label for validation + preview suggestion (never auto-saved!)
                yr_part = f"Y{year_val}" if year_val is not None else "Y?"
                sec_code = f"{dept}-{yr_part}-{sec_raw}".strip("-") if sec_raw else f"{dept}-{yr_part}"
                sec_display = f"{dept} {yr_part} {sec_raw}".strip()
                sec_enroll = 50
                suggested_sections.setdefault(
                    normalize_key(sec_code),
                    {
                        "code": sec_code,
                        "department": dept,
                        "year": year_val,
                        "section": sec_raw or "(single)",
                        "first_row": r,
                    },
                )

            # Resolve or suggest room (case-insensitive)
            room_obj = rooms_by_key.get(normalize_key(room_raw)) if room_raw else None
            if room_obj is not None:
                room_code = room_obj.code
                room_cap = room_obj.capacity
                room_bldg = room_obj.building
            else:
                room_code = room_raw.upper() if room_raw else "UNKNOWN"
                room_cap = 100
                room_bldg = ""
                if room_raw:
                    suggested_rooms.setdefault(
                        normalize_key(room_raw),
                        {"code": room_raw, "normalized_code": room_code, "first_row": r},
                    )
                else:
                    add_issue("error", r, "Room", "missing_room", f"Row {r}: Room is blank.")

            # TEXT-first Ethiopian date reading + Excel swapped datetime detection
            day_label: str | None = None
            eth_date: EthiopianDate | None = None
            if isinstance(raw_date, (datetime, date)):
                # Excel converted e.g. '7/3/2019' under M/D/YYYY into 2019-07-03 (month & day swapped!)
                g_m, g_d, g_y = raw_date.month, raw_date.day, raw_date.year
                add_issue(
                    "warning",
                    r,
                    "Date",
                    "excel_swapped_date",
                    f"Row {r}: Excel stored Date as datetime {raw_date.strftime('%Y-%m-%d')} "
                    f"(likely swapped from Ethiopian text '{g_m}/{g_d}/{g_y}'). Save dates as text.",
                )
                # Use the unswapped candidate for clash analysis if valid, while keeping the warning
                candidate = try_parse_ethiopian_date(f"{g_m}/{g_d}/{g_y}")
                if candidate is not None:
                    eth_date = candidate
                    day_label = format_ethiopian_short(candidate)
                else:
                    day_label = raw_date.strftime("%Y-%m-%d")
            else:
                txt_d = _clean(raw_date)
                if not txt_d:
                    add_issue("error", r, "Date", "missing_date", f"Row {r}: Date is blank.")
                else:
                    try:
                        eth_date = parse_ethiopian_date(txt_d)
                        day_label = format_ethiopian_short(eth_date)
                        valid_months[eth_date.month] += 1
                    except ValueError as exc:
                        add_issue("error", r, "Date", "invalid_ethiopian_date", f"Row {r}: {exc}")
                        day_label = txt_d

            # Time (Ethiopian clock)
            start_min: int | None = None
            slot_code = ""
            slot_label = ""
            try:
                start_min, t_warn = _parse_clock_cell(raw_time, use_ethiopian=use_ethiopian_clock)
                if t_warn:
                    add_issue("warning", r, "Time", "ambiguous_time", f"Row {r}: {t_warn}")
                if start_min is not None:
                    eth_t = format_ethiopian_clock(start_min)
                    slot_code = f"T_{eth_t.replace(':', '')}"
                    slot_label = f"{eth_t} EC"
                else:
                    add_issue("error", r, "Time", "missing_time", f"Row {r}: Time is blank.")
            except ValueError as exc:
                add_issue("error", r, "Time", "invalid_time", f"Row {r}: {exc}")

            parsed_rows.append(
                {
                    "row": r,
                    "department": dept,
                    "year": year_val,
                    "sem": sem_val,
                    "sec_raw": sec_raw,
                    "sec_code": sec_code,
                    "sec_display": sec_display,
                    "sec_enroll": sec_enroll,
                    "course_code": course_code or f"ROW-{r}",
                    "course_title": course_title or course_code or f"Row {r}",
                    "day_label": day_label,
                    "eth_date": eth_date,
                    "slot_code": slot_code,
                    "slot_label": slot_label,
                    "start_minute": start_min,
                    "room_code": room_code,
                    "room_cap": room_cap,
                    "room_bldg": room_bldg,
                }
            )

        # Detect off-month dates against dominant exam month (e.g. 10/7/2019 in a month-3 block)
        dominant_month = valid_months.most_common(1)[0][0] if valid_months else None
        if dominant_month is not None and valid_months[dominant_month] >= 3:
            for item in parsed_rows:
                ed = item["eth_date"]
                if ed is not None and ed.month != dominant_month:
                    add_issue(
                        "warning",
                        item["row"],
                        "Date",
                        "off_month_date",
                        f"Row {item['row']}: Date '{item['day_label']}' is in month {ed.month}, "
                        f"outside the main exam month ({dominant_month}). Possible typo.",
                    )

        # Build in-memory ExamImportData & ExamPlacements to run the official exam validator
        days_ordered: list[str] = []
        seen_d: set[str] = set()
        slots_by_code: dict[str, ExamSlot] = {}
        rooms_in_mem: dict[str, ExamRoom] = {}
        secs_in_mem: dict[str, ExamSection] = {}
        exam_items: list[ExamItem] = []
        placements: list[ExamPlacement] = []
        row_by_exam_code: dict[str, int] = {}

        for item in parsed_rows:
            if item["day_label"] and normalize_key(item["day_label"]) not in seen_d:
                seen_d.add(normalize_key(item["day_label"]))
                days_ordered.append(item["day_label"])
            if item["slot_code"] and normalize_key(item["slot_code"]) not in slots_by_code:
                slots_by_code[normalize_key(item["slot_code"])] = ExamSlot(
                    code=item["slot_code"],
                    label=item["slot_label"],
                    order=item["start_minute"] or 0,
                    row=item["row"],
                    start_minute=item["start_minute"],
                    duration_minutes=default_duration,
                )
            rk = normalize_key(item["room_code"])
            if rk not in rooms_in_mem and item["room_code"] != "UNKNOWN":
                rooms_in_mem[rk] = ExamRoom(
                    code=item["room_code"],
                    building=item["room_bldg"],
                    capacity=item["room_cap"],
                    row=item["row"],
                )
            sk = normalize_key(item["sec_code"])
            if sk not in secs_in_mem:
                secs_in_mem[sk] = ExamSection(
                    code=item["sec_code"],
                    program=item["department"],
                    year=item["year"] or 1,
                    enrollment=item["sec_enroll"],
                    display_name=item["sec_display"],
                    row=item["row"],
                )

            ex_code = f"R{item['row']}-{item['sec_code']}-{item['course_code']}"
            row_by_exam_code[ex_code] = item["row"]
            exam_items.append(
                ExamItem(
                    code=ex_code,
                    course_code=item["course_code"],
                    course_name=item["course_title"],
                    section_codes=(item["sec_code"],),
                    common_group="",
                    invigilators=(),
                    min_capacity=1,
                    row=item["row"],
                )
            )
            if item["day_label"] and item["slot_code"] and item["room_code"] != "UNKNOWN":
                placements.append(
                    ExamPlacement(
                        exam_code=ex_code,
                        day=item["day_label"],
                        slot_code=item["slot_code"],
                        room_code=item["room_code"],
                    )
                )

        # Sort days chronologically when Ethiopian dates parse cleanly
        def _day_sort_key(lbl: str) -> tuple[int, Any]:
            ed = try_parse_ethiopian_date(lbl)
            return (0, ed) if ed is not None else (1, lbl)

        days_ordered.sort(key=_day_sort_key)
        slots_sorted = tuple(sorted(slots_by_code.values(), key=lambda s: (s.order, s.code)))
        exam_data = ExamImportData(
            settings=ExamSettings(
                title="Imported BDU Exam Schedule",
                exam_days=tuple(days_ordered),
                exam_duration_minutes=default_duration,
                use_ethiopian_clock=use_ethiopian_clock,
            ),
            slots=slots_sorted,
            rooms=rooms_in_mem,
            sections=secs_in_mem,
            invigilators={},
            exams=tuple(exam_items),
        )
        report = validate_exams(exam_data, tuple(placements))

        # Enrich each validator violation with exact Excel row references
        enriched_violations: list[dict[str, Any]] = []
        for v in report.violations:
            referenced_rows = sorted(
                {
                    row_num
                    for code, row_num in row_by_exam_code.items()
                    if code in v.message
                }
            )
            enriched_violations.append(
                {
                    "kind": v.kind,
                    "rule_label": rule_label(v.kind),
                    "message": v.message,
                    "rows": referenced_rows,
                }
            )

        return {
            "ok": len(enriched_violations) == 0 and not any(i["severity"] == "error" for i in issues),
            "rows_parsed": len(parsed_rows),
            "issues": issues,
            "violations": enriched_violations,
            "suggested_sections": list(suggested_sections.values()),
            "suggested_rooms": list(suggested_rooms.values()),
            "exam_data": exam_data,
            "placements": tuple(placements),
        }
    finally:
        wb.close()


_KNOWN_RULE_LABELS = frozenset(
    {
        "unknown_exam",
        "unknown_section",
        "unknown_invigilator",
        "occurrence",
        "day",
        "slot",
        "allowed_slot",
        "room",
        "room_capacity",
        "room_clash",
        "room_time_overlap",
        "section_daily_limit",
        "min_rest_days",
        "common_course_sync",
        "invigilator_clash",
        "invigilator_time_overlap",
        "invigilator_availability",
    }
)

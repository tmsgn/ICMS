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

from .campus import get_or_create_campus_lecturer_exact
from .display import rule_label
from .engine.ethiopian import (
    ETHIOPIAN_MONTHS_EN,
    EthiopianDate,
    ethiopian_days_between,
    ethiopian_to_jdn,
    ethiopian_weekday,
    format_ethiopian_clock,
    format_ethiopian_short,
    parse_ethiopian_clock,
    parse_ethiopian_date,
    parse_western_clock,
    try_parse_ethiopian_date,
)
from .engine.exam import (
    DEFAULT_BDU_YEAR_USUAL_SLOTS,
    EXCEPTION_ONLY_START_MINUTE,
    ExamImportData,
    ExamInvigilator,
    ExamItem,
    ExamPlacement,
    ExamRoom,
    ExamSection,
    ExamSettings,
    ExamSlot,
    normalize_exam_kind,
    normalize_program_year_usual_slots,
    normalize_year_usual_slots,
    parse_clock_spec,
    usual_time_for_section,
    usual_time_for_year,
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
        ("exam_duration_minutes", 90),
        ("w_exam_room_stability", 30),
        ("min_rest_days", 0),
        ("min_rest_days_hard", "no"),
        ("seating_ratio", 1.0),
        ("use_ethiopian_clock", "yes"),
    ]:
        ws_set.append([key, val])

    # 2. ExamSlots
    ws_slots = wb.create_sheet("ExamSlots")
    ws_slots.append(["code", "label", "start_time", "duration_minutes", "sort_order"])
    for row in [
        ("AM", "Morning (2:30-4:00 EC)", "2:30", 90, 0),
        ("PM", "Afternoon (8:00-9:30 EC)", "8:00", 90, 1),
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
            "fixed_date",
            "fixed_slot",
        ]
    )
    for row in [
        ("Computing", 3, "SE-3A", "SE301", "Database Systems", "CMN-SE301", "AM", 0, "Invigilator 1", "", ""),
        ("Computing", 3, "CS-3A", "SE301", "Database Systems", "CMN-SE301", "AM", 0, "Invigilator 2", "", ""),
        ("Computing", 3, "SE-3A", "SE302", "Operating Systems", "", "AM", 0, "", "", ""),
    ]:
        ws_ex.append(list(row))
    for r in range(2, ws_ex.max_row + 1):
        c_fd = ws_ex.cell(r, 10)
        c_fd.data_type = "s"
        c_fd.number_format = "@"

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
            elif key in {"min_rest_days_hard", "use_ethiopian_clock"}:
                txt = _clean(val).casefold()
                if txt in _BOOL_TRUE:
                    settings_updates[key] = True
                elif txt in _BOOL_FALSE:
                    settings_updates[key] = False
                else:
                    errors.append(Issue("ExamSettings", r_num, "value", f"'{key}' must be yes or no."))
            elif key in {"title", "allow_shared_room"}:
                pass  # legacy setting accepted and ignored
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
                    if ethiopian_weekday(ed) == "Sunday":
                        errors.append(
                            Issue(
                                "ExamDays",
                                r_num,
                                "date",
                                f"Exam day '{txt}' falls on a Sunday; Sunday exams are not allowed (Saturday is allowed).",
                            )
                        )
                        continue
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
            fixed_date_raw = _cell(row, h_ex, "fixed_date")
            fixed_slot_val = _clean(_cell(row, h_ex, "fixed_slot"))

            fixed_day_val = ""
            if isinstance(fixed_date_raw, (datetime, date)):
                d_str = fixed_date_raw.strftime("%Y-%m-%d")
                errors.append(
                    Issue(
                        "Exams",
                        r_num,
                        "fixed_date",
                        f"Cell contains an Excel date ({d_str}) instead of Ethiopian text D/M/YYYY.",
                    )
                )
            else:
                fd_txt = _clean(fixed_date_raw)
                if fd_txt:
                    if any(ch in fd_txt for ch in ("/", "-")) and any(ch.isdigit() for ch in fd_txt):
                        try:
                            fd_txt = format_ethiopian_short(parse_ethiopian_date(fd_txt))
                        except ValueError as exc:
                            errors.append(Issue("Exams", r_num, "fixed_date", str(exc)))
                            fd_txt = ""
                    if fd_txt:
                        if normalize_key(fd_txt) not in seen_days:
                            errors.append(
                                Issue(
                                    "Exams",
                                    r_num,
                                    "fixed_date",
                                    f"Fixed date '{fd_txt}' is not defined in ExamDays.",
                                )
                            )
                        else:
                            fixed_day_val = fd_txt

            if fixed_slot_val and normalize_key(fixed_slot_val) not in seen_slots:
                errors.append(
                    Issue(
                        "Exams",
                        r_num,
                        "fixed_slot",
                        f"Fixed slot '{fixed_slot_val}' is not defined in ExamSlots.",
                    )
                )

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
                    "fixed_day": fixed_day_val,
                    "fixed_slot_code": fixed_slot_val,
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
    exam_kind: str = "mid",
    import_batch_id: int | None = None,
    allow_delete: bool = False,
) -> dict[str, Any]:
    """Upsert parsed exam workbook into ``term`` for ``exam_kind`` ('mid' or 'final')."""
    from .repository import update_exam_kind_config

    kind = normalize_exam_kind(exam_kind)
    updates = dict(parsed.settings_updates)
    updates["exam_days"] = list(parsed.exam_days)
    update_exam_kind_config(term, kind, updates)

    warnings: list[str] = []
    existing_slots = {
        normalize_key(s.code): s
        for s in db.scalars(
            select(TTExamSlot).where(TTExamSlot.term_id == term.id, TTExamSlot.exam_kind == kind)
        )
    }
    seen_slots: set[str] = set()
    for sl in parsed.slots:
        k = normalize_key(sl["code"])
        seen_slots.add(k)
        is_exc = bool(
            sl.get(
                "is_exception_only",
                sl.get("start_minute") == EXCEPTION_ONLY_START_MINUTE,
            )
        )
        obj = existing_slots.get(k)
        if obj is None:
            obj = TTExamSlot(
                term_id=term.id,
                exam_kind=kind,
                code=sl["code"],
                label=sl["label"],
                sort_order=sl["sort_order"],
                start_minute=sl["start_minute"],
                duration_minutes=sl["duration_minutes"],
                is_exception_only=is_exc,
            )
            db.add(obj)
            existing_slots[k] = obj
        else:
            obj.label = sl["label"]
            obj.sort_order = sl["sort_order"]
            obj.start_minute = sl["start_minute"]
            obj.duration_minutes = sl["duration_minutes"]
            obj.is_exception_only = is_exc

    existing_invigs = {
        normalize_key(i.name): i
        for i in db.scalars(
            select(TTExamInvigilator).where(
                TTExamInvigilator.term_id == term.id,
                TTExamInvigilator.exam_kind == kind,
            )
        )
    }
    seen_invigs: set[str] = set()
    for inv in parsed.invigilators:
        k = normalize_key(inv["name"])
        seen_invigs.add(k)
        obj = existing_invigs.get(k)
        campus_lec = get_or_create_campus_lecturer_exact(db, name=inv["name"])
        if obj is None:
            obj = TTExamInvigilator(
                term_id=term.id,
                exam_kind=kind,
                name=inv["name"],
                available_days=list(inv.get("available_days") or []),
                campus_lecturer_id=campus_lec.id,
            )
            db.add(obj)
            existing_invigs[k] = obj
        elif obj.campus_lecturer_id is None:
            obj.campus_lecturer_id = campus_lec.id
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
            .where(TTExam.term_id == term.id, TTExam.exam_kind == kind)
        )
    }
    seen_exams: set[str] = set()
    for item in parsed.exams:
        k = normalize_key(item["code"])
        seen_exams.add(k)
        sec_objs = [sections_by_code[normalize_key(sc)] for sc in item["section_codes"] if normalize_key(sc) in sections_by_code]
        inv_objs = [existing_invigs[normalize_key(n)] for n in item["invigilators"] if normalize_key(n) in existing_invigs]
        allowed = item.get("allowed_slots") or None
        fixed_day = (item.get("fixed_day") or "").strip() or None
        fixed_slot_code = (item.get("fixed_slot_code") or "").strip() or None
        rest_exc = bool(item.get("rest_day_exception", False))
        rest_reason = str(item.get("rest_day_exception_reason") or "").strip()
        obj = existing_exams.get(k)
        if obj is None:
            obj = TTExam(
                term_id=term.id,
                exam_kind=kind,
                code=item["code"],
                course_code=item["course_code"],
                course_name=item["course_name"],
                common_group=item.get("common_group") or "",
                min_capacity=int(item.get("min_capacity") or 0),
                allowed_slot_codes=allowed,
                fixed_day=fixed_day,
                fixed_slot_code=fixed_slot_code,
                rest_day_exception=rest_exc,
                rest_day_exception_reason=rest_reason,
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
            obj.fixed_day = fixed_day
            obj.fixed_slot_code = fixed_slot_code
            obj.rest_day_exception = rest_exc
            obj.rest_day_exception_reason = rest_reason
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
                .where(TTVersion.term_id == term.id, TTVersion.exam_kind == kind)
            )
        )
        ref_slot_ids = set(
            db.scalars(
                select(TTExamPlacement.slot_id)
                .join(TTVersion, TTExamPlacement.version_id == TTVersion.id)
                .where(TTVersion.term_id == term.id, TTVersion.exam_kind == kind)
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


_SUGGESTED_EXCLUDE_RE = re.compile(r"\b(?:seminar|project|internship|practicum|thesis)\b")


def _normalize_course_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.casefold().replace("&", " and ")).strip()


_TITLE_STOP_WORDS = frozenset(
    {
        "of",
        "and",
        "in",
        "for",
        "to",
        "the",
        "a",
        "an",
        "with",
        "on",
        "introduction",
        "intro",
        "fundamentals",
        "fundamental",
        "principles",
        "basic",
        "basics",
        "general",
    }
)

_TITLE_ABBREVS: dict[str, str] = {
    "algorithm": "ALGO",
    "algorithms": "ALGO",
    "analysis": "ANL",
    "anthropology": "ANTH",
    "application": "APP",
    "applications": "APP",
    "architecture": "ARCH",
    "artificial": "ART",
    "calculus": "CALC",
    "chemistry": "CHEM",
    "circuit": "CKT",
    "circuits": "CKT",
    "communication": "COMM",
    "communications": "COMM",
    "communicative": "COMM",
    "compiler": "CMPL",
    "computer": "COMP",
    "computing": "COMP",
    "database": "DB",
    "databases": "DB",
    "design": "DSN",
    "development": "DEV",
    "device": "DEV",
    "devices": "DEV",
    "differential": "DIFF",
    "digital": "DIG",
    "discrete": "DISC",
    "distributed": "DIST",
    "economics": "ECON",
    "education": "EDU",
    "electricity": "ELEC",
    "electronic": "ELTX",
    "electronics": "ELTX",
    "embedded": "EMB",
    "emerging": "EMRG",
    "engineering": "ENG",
    "english": "ENG",
    "entrepreneurship": "ENTR",
    "equations": "EQ",
    "ethics": "ETH",
    "geography": "GEOG",
    "graphics": "GFX",
    "history": "HIST",
    "inclusiveness": "INCL",
    "information": "INFO",
    "intelligence": "AI",
    "laboratory": "LAB",
    "language": "LANG",
    "learning": "LRN",
    "logic": "LOG",
    "machine": "ML",
    "management": "MGMT",
    "mathematics": "MATH",
    "methods": "METH",
    "microcontroller": "UCTRL",
    "microprocessor": "UPROC",
    "mobile": "MOB",
    "network": "NET",
    "networking": "NET",
    "networks": "NET",
    "numerical": "NUM",
    "object": "OBJ",
    "operating": "OP",
    "organization": "ORG",
    "oriented": "ORI",
    "physics": "PHYS",
    "probability": "PROB",
    "professional": "PROF",
    "programming": "PROG",
    "psychology": "PSYC",
    "research": "RES",
    "science": "SCI",
    "sciences": "SCI",
    "security": "SEC",
    "skill": "SKL",
    "skills": "SKL",
    "software": "SW",
    "statistical": "STAT",
    "statistics": "STAT",
    "structure": "STR",
    "structures": "STR",
    "system": "SYS",
    "systems": "SYS",
    "technical": "TECH",
    "technologies": "TECH",
    "technology": "TECH",
    "wireless": "WL",
    "writing": "WRT",
}

_ROMAN_OR_NUM_RE = re.compile(r"^(?:i|ii|iii|iv|v|\d+)$")


def _fit_tokens(tokens: list[str], max_len: int) -> str:
    """Join whole tokens with '-' up to ``max_len``, never slicing mid-word.

    Preserves a trailing numeral/Roman suffix (e.g. 'I', 'II') when present.
    """
    if not tokens:
        return "COMMON"
    joined = "-".join(tokens)
    if len(joined) <= max_len:
        return joined

    suffix = tokens[-1] if len(tokens) > 1 and _ROMAN_OR_NUM_RE.fullmatch(tokens[-1].casefold()) else None
    body = tokens[:-1] if suffix is not None else tokens
    reserve = len(suffix) + 1 if suffix is not None else 0

    kept: list[str] = []
    used = 0
    for tok in body:
        add_len = len(tok) if not kept else len(tok) + 1
        if used + add_len + reserve <= max_len:
            kept.append(tok)
            used += add_len
        elif not kept:
            # First word alone exceeds max_len: fall back to keeping its upper stem
            kept.append(tok[: max(1, max_len - reserve)])
            break
        else:
            break
    if suffix is not None:
        kept.append(suffix)
    return "-".join(kept)


def _title_slug(norm_title: str, *, max_len: int = 20) -> str:
    """Build a concise, readable, word-boundary slug for cross-dept common titles."""
    all_tokens = [t for t in norm_title.split() if t]
    if not all_tokens:
        return "COMMON"
    meaningful = [t for t in all_tokens if t not in _TITLE_STOP_WORDS] or all_tokens

    full_upper = [t.upper() for t in meaningful]
    full_joined = "-".join(full_upper)
    if len(full_joined) <= max_len:
        return full_joined

    abbrev_tokens = [_TITLE_ABBREVS.get(t, t.upper()) for t in meaningful]
    return _fit_tokens(abbrev_tokens, max_len)


def derive_exams_from_offerings(
    db: Session, term: TTTerm, *, exam_kind: str = "mid"
) -> dict[str, Any]:
    """Derive one exam per (section, course) with a lecture offering, detecting common courses.

    Groups exams sharing the same ``course_code`` across 2+ sections
    (``grouping_reason = "same_code"``) and cross-department courses sharing
    identical normalized ``course_title`` across 2+ sections
    (``grouping_reason = "same_title"``) cleanly via union-find.
    Also detects cross-year common groups whose years have conflicting usual times.
    """
    from .repository import get_exam_kind_config

    kind = normalize_exam_kind(exam_kind)
    kind_cfg = get_exam_kind_config(term, kind)
    year_usual_slots = normalize_year_usual_slots(
        kind_cfg.get("year_usual_slots")
        if kind_cfg.get("year_usual_slots") is not None
        else DEFAULT_BDU_YEAR_USUAL_SLOTS
    )
    program_year_usual_slots = normalize_program_year_usual_slots(
        kind_cfg.get("program_year_usual_slots")
    )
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
    seating_ratio = float(kind_cfg.get("seating_ratio", 1.0))

    # Collect unique (section_code, course_code) pairs from lecture / lec_tut offerings
    pairs: dict[tuple[str, str], tuple[TTSection, str, str]] = {}
    for off in offerings:
        if off.session_type.casefold() not in {"lecture", "lec_tut"}:
            continue
        course_code = off.course.code if off.course else off.code
        course_name = off.course.name if off.course else off.name
        ck = normalize_key(course_code)
        for sec in off.sections:
            sk = normalize_key(sec.code)
            pairs.setdefault((sk, ck), (sec, course_code, course_name))

    sorted_entries = sorted(pairs.items(), key=lambda kv: (kv[1][0].code, kv[1][1]))
    parent = list(range(len(sorted_entries)))

    def _find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def _union(i: int, j: int) -> None:
        ri, rj = _find(i), _find(j)
        if ri != rj:
            parent[rj] = ri

    by_code_idx: dict[str, list[int]] = defaultdict(list)
    by_title_idx: dict[str, list[int]] = defaultdict(list)
    norm_titles: list[str] = []
    for idx, ((_sk, ck), (_sec, _cc, cname)) in enumerate(sorted_entries):
        by_code_idx[ck].append(idx)
        nt = _normalize_course_title(cname)
        norm_titles.append(nt)
        if nt:
            by_title_idx[nt].append(idx)

    # First union exact same course_code; then union exact same normalized course_title
    for idxs in by_code_idx.values():
        for j in idxs[1:]:
            _union(idxs[0], j)
    for idxs in by_title_idx.values():
        for j in idxs[1:]:
            _union(idxs[0], j)

    components: dict[int, list[int]] = defaultdict(list)
    for idx in range(len(sorted_entries)):
        components[_find(idx)].append(idx)

    group_info: dict[int, tuple[str, str | None]] = {}
    used_group_ids: set[str] = set()
    sorted_components = sorted(components.values(), key=lambda ids: ids[0])

    # Pass 1: assign same_code groups first so they own CMN-{course_code} cleanly.
    same_title_components: list[list[int]] = []
    for comp_idxs in sorted_components:
        sec_keys = {sorted_entries[i][0][0] for i in comp_idxs}
        if len(sec_keys) < 2:
            for i in comp_idxs:
                group_info[i] = ("", None)
            continue
        code_keys = {sorted_entries[i][0][1] for i in comp_idxs}
        if len(code_keys) == 1:
            cc = sorted_entries[comp_idxs[0]][1][1]
            cg = f"CMN-{cc}"
            used_group_ids.add(normalize_key(cg))
            for i in comp_idxs:
                group_info[i] = (cg, "same_code")
        else:
            same_title_components.append(comp_idxs)

    # Pass 2: assign concise, collision-free, word-boundary CMN-* IDs for same_title groups.
    for comp_idxs in same_title_components:
        nt = next((norm_titles[i] for i in comp_idxs if norm_titles[i]), "COMMON")
        base_slug = _title_slug(nt) or "COMMON"
        cg = f"CMN-{base_slug}"
        cnt = 2
        while normalize_key(cg) in used_group_ids:
            suffix = f"-{cnt}"
            trimmed = _fit_tokens(base_slug.split("-"), max_len=max(4, 24 - len(suffix)))
            cg = f"CMN-{trimmed}{suffix}"
            cnt += 1
        used_group_ids.add(normalize_key(cg))
        for i in comp_idxs:
            group_info[i] = (cg, "same_title")

    items: list[dict[str, Any]] = []
    common_groups_used: set[str] = set()
    for idx, ((_sk, _ck), (sec, course_code, course_name)) in enumerate(sorted_entries):
        common_group, grouping_reason = group_info[idx]
        if common_group:
            common_groups_used.add(common_group)
        min_cap = max(1, math.ceil(sec.enrollment * seating_ratio)) if sec.enrollment > 0 else 0
        suggested_exclude = bool(_SUGGESTED_EXCLUDE_RE.search(norm_titles[idx]))
        items.append(
            {
                "code": f"EX-{sec.code}-{course_code}",
                "department": sec.department.name if sec.department else sec.program,
                "year": sec.year,
                "section_codes": [sec.code],
                "course_code": course_code,
                "course_name": course_name,
                "common_group": common_group,
                "grouping_reason": grouping_reason,
                "suggested_exclude": suggested_exclude,
                "min_capacity": min_cap,
                "allowed_slots": [],
                "invigilators": [],
                "fixed_day": None,
                "fixed_slot_code": None,
            }
        )

    # Detect cross-year and cross-program common exam groups with conflicting usual times
    cg_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        if it["common_group"]:
            cg_buckets[normalize_key(it["common_group"])].append(it)
    cross_year_common_groups: list[dict[str, Any]] = []
    for gk in sorted(cg_buckets):
        members = cg_buckets[gk]
        secs_by_year: dict[int, list[str]] = defaultdict(list)
        usual_by_section: dict[str, str | None] = {}
        usual_by_year_sets: dict[int, list[str]] = defaultdict(list)
        distinct_usual: list[str] = []
        for m in members:
            yr = int(m["year"] or 0)
            dept_label = str(m.get("department") or "").strip()
            for sc in m["section_codes"]:
                if yr > 0 and sc not in secs_by_year[yr]:
                    secs_by_year[yr].append(sc)
                sec_obj = pairs.get((sc, m["course_code"]))
                prog_label = (
                    (sec_obj[0].program or "").strip() if sec_obj is not None else ""
                ) or dept_label
                u = usual_time_for_section(
                    ExamSection(
                        code=sc,
                        program=prog_label,
                        year=yr,
                        enrollment=1,
                        display_name=sc,
                        row=1,
                        department=dept_label,
                    ),
                    year_usual_slots,
                    program_year_usual_slots,
                )
                usual_by_section[sc] = u
                if u:
                    if u not in distinct_usual:
                        distinct_usual.append(u)
                    if yr > 0 and u not in usual_by_year_sets[yr]:
                        usual_by_year_sets[yr].append(u)
        years = sorted(secs_by_year)
        has_conflict = len(distinct_usual) > 1
        if len(years) <= 1 and not has_conflict:
            continue
        usual_by_year: dict[str, str | None] = {}
        for yr in years:
            u_list = usual_by_year_sets.get(yr, [])
            if len(u_list) == 1:
                usual_by_year[str(yr)] = u_list[0]
            elif len(u_list) > 1:
                usual_by_year[str(yr)] = " / ".join(u_list)
            else:
                usual_by_year[str(yr)] = usual_time_for_year(yr, year_usual_slots)
        cross_year_common_groups.append(
            {
                "common_group": members[0]["common_group"],
                "exam_codes": [m["code"] for m in members],
                "course_codes": sorted({m["course_code"] for m in members}),
                "course_names": sorted({m["course_name"] for m in members}),
                "years": years,
                "sections_by_year": {str(yr): sorted(secs) for yr, secs in sorted(secs_by_year.items())},
                "usual_times_by_year": usual_by_year,
                "usual_times_by_section": dict(sorted(usual_by_section.items())),
                "distinct_usual_times": distinct_usual,
                "has_time_conflict": has_conflict,
                "chosen_slot_codes": [],
                "chosen_slot_code": None,
                "needs_officer_choice": has_conflict,
            }
        )

    return {
        "term_id": term.id,
        "exam_kind": kind,
        "counts": {
            "exams": len(items),
            "sections": len({it["section_codes"][0] for it in items}),
            "common_groups": len(common_groups_used),
        },
        "cross_year_common_groups": cross_year_common_groups,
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


_BDU_HEADER_ALIASES: dict[str, str] = {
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
_BDU_REQUIRED_HEADERS = frozenset({"department", "year", "course_code", "date", "time", "room"})


def _match_bdu_header(row_vals: tuple[object, ...]) -> dict[str, int] | None:
    found: dict[str, int] = {}
    for c_idx, v in enumerate(row_vals, start=1):
        k = normalize_key(_clean(v))
        if k in _BDU_HEADER_ALIASES:
            found[_BDU_HEADER_ALIASES[k]] = c_idx
    return found if _BDU_REQUIRED_HEADERS.issubset(found.keys()) else None


def looks_like_bdu_flat_exam_sheet(raw: bytes) -> bool:
    """Return True if an uploaded .xlsx workbook looks like a BDU flat mid-exam schedule."""
    try:
        wb = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        return False
    try:
        for ws in wb.worksheets:
            for row_vals in ws.iter_rows(min_row=1, max_row=10, values_only=True):
                if _match_bdu_header(tuple(row_vals)) is not None:
                    return True
        return False
    except Exception:  # noqa: BLE001
        return False
    finally:
        wb.close()


def _ordinal(n: int) -> str:
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _human_section_label(dept: str, year: int | None, sec_raw: str) -> str:
    parts: list[str] = []
    if dept:
        parts.append(dept)
    if year is not None:
        parts.append(f"{_ordinal(year)} year")
    if sec_raw:
        parts.append(sec_raw)
    return " ".join(parts) if parts else "Unknown section"


def _human_exam_ref(item: dict[str, Any]) -> str:
    return f"row {item['row']}, {item['human_section']}, {item['course_code']}"


def analyze_bdu_flat_exam_sheet(
    raw: bytes,
    *,
    term_sections: list[TTSection],
    term_rooms: list[TTRoom],
    default_duration: int | None = None,
    use_ethiopian_clock: bool = True,
    expected_year: int | None = None,
    exam_kind: str = "mid",
    year_usual_slots: tuple[tuple[str, str], ...] = DEFAULT_BDU_YEAR_USUAL_SLOTS,
    program_year_usual_slots: tuple[tuple[str, str], ...] = (),
    period_start: str | None = None,
    period_end: str | None = None,
) -> dict[str, Any]:
    """Parse a BDU flat mid/final exam schedule sheet and validate clashes, rest days, times, and dates."""
    kind = normalize_exam_kind(exam_kind)
    effective_duration = (
        int(default_duration)
        if default_duration is not None
        else (180 if kind == "final" else 90)
    )
    issues: list[dict[str, Any]] = []

    period_start_ed: EthiopianDate | None = None
    period_end_ed: EthiopianDate | None = None
    if period_start and period_start.strip():
        try:
            period_start_ed = parse_ethiopian_date(period_start.strip())
        except ValueError as exc:
            issues.append(
                {
                    "severity": "error",
                    "row": 0,
                    "column": "Date",
                    "kind": "invalid_period_bound",
                    "rule_label": "Invalid exam period start",
                    "message": f"Exam period start '{period_start}': {exc}",
                }
            )
    if period_end and period_end.strip():
        try:
            period_end_ed = parse_ethiopian_date(period_end.strip())
        except ValueError as exc:
            issues.append(
                {
                    "severity": "error",
                    "row": 0,
                    "column": "Date",
                    "kind": "invalid_period_bound",
                    "rule_label": "Invalid exam period end",
                    "message": f"Exam period end '{period_end}': {exc}",
                }
            )

    def add_issue(
        severity: str,
        row: int,
        column: str,
        kind_code: str,
        message: str,
        *,
        rows: list[int] | None = None,
        count: int | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "severity": severity,
            "row": row,
            "column": column,
            "kind": kind_code,
            "rule_label": (
                rule_label(kind_code)
                if kind_code in _KNOWN_RULE_LABELS
                else kind_code.replace("_", " ").capitalize()
            ),
            "message": message,
        }
        if rows is not None:
            entry["rows"] = rows
        if count is not None:
            entry["count"] = count
        issues.append(entry)

    try:
        wb = load_workbook(BytesIO(raw), data_only=True)
    except Exception as exc:  # noqa: BLE001
        add_issue("error", 0, "", "workbook_error", f"Could not open Excel file: {exc}")
        return {
            "ok": False,
            "exam_kind": kind,
            "rows_parsed": 0,
            "schedule_year": expected_year,
            "exam_duration_minutes": effective_duration,
            "issues": issues,
            "violations": [],
            "unchecked_rows": [],
            "excel_datetime_rows": [],
            "room_capacity_checked": False,
            "room_capacity_note": None,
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

        for ws in wb.worksheets:
            for r_idx in range(1, min(10, ws.max_row + 1)):
                vals = tuple(ws.cell(r_idx, c).value for c in range(1, ws.max_column + 1))
                matched = _match_bdu_header(vals)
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
                "exam_kind": kind,
                "rows_parsed": 0,
                "schedule_year": expected_year,
                "exam_duration_minutes": effective_duration,
                "issues": issues,
                "violations": [],
                "unchecked_rows": [],
                "excel_datetime_rows": [],
                "room_capacity_checked": False,
                "room_capacity_note": None,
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
        valid_years: Counter[int] = Counter()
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
            human_sec = _human_section_label(dept, year_val, sec_raw)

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
                sec_display = sec_obj.display_name or human_sec
                sec_enroll = sec_obj.enrollment
            else:
                yr_part = f"Y{year_val}" if year_val is not None else "Y?"
                sec_code = f"{dept}-{yr_part}-{sec_raw}".strip("-") if sec_raw else f"{dept}-{yr_part}"
                sec_display = human_sec
                sec_enroll = 50
                suggested_sections.setdefault(
                    normalize_key(sec_code),
                    {
                        "code": sec_code,
                        "label": human_sec,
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
                room_disp = room_obj.code
                room_cap = room_obj.capacity
                room_bldg = room_obj.building
            else:
                room_code = room_raw.upper() if room_raw else "UNKNOWN"
                room_disp = room_code
                room_cap = 100
                room_bldg = ""
                if room_raw:
                    suggested_rooms.setdefault(
                        normalize_key(room_raw),
                        {"code": room_raw, "normalized_code": room_code, "first_row": r},
                    )
                else:
                    add_issue("error", r, "Room", "missing_room", f"Row {r}: Room is blank.")

            # TEXT-first Ethiopian date reading + strict validation (year typos like 2109 / 209 are ERRORS)
            day_label: str | None = None
            eth_date: EthiopianDate | None = None
            date_valid = False
            from_excel_datetime = False
            unchecked_reason: str | None = None
            if isinstance(raw_date, (datetime, date)):
                raw_date_display = raw_date.strftime("%Y-%m-%d")
                g_m, g_d, g_y = raw_date.month, raw_date.day, raw_date.year
                try:
                    candidate = parse_ethiopian_date(f"{g_m}/{g_d}/{g_y}")
                    eth_date = candidate
                    day_label = format_ethiopian_short(candidate)
                    date_valid = True
                    from_excel_datetime = True
                    valid_years[candidate.year] += 1
                except ValueError as exc:
                    unchecked_reason = str(exc)
                    add_issue(
                        "error",
                        r,
                        "Date",
                        "invalid_ethiopian_date",
                        f"Row {r}: {exc} (stored as Excel datetime {raw_date_display}). Not checked for clashes.",
                    )
            else:
                txt_d = _clean(raw_date)
                raw_date_display = txt_d
                if not txt_d:
                    unchecked_reason = "Date is blank"
                    add_issue("error", r, "Date", "missing_date", f"Row {r}: Date is blank. Not checked for clashes.")
                else:
                    try:
                        eth_date = parse_ethiopian_date(txt_d)
                        day_label = format_ethiopian_short(eth_date)
                        date_valid = True
                        valid_years[eth_date.year] += 1
                    except ValueError as exc:
                        unchecked_reason = str(exc)
                        add_issue(
                            "error",
                            r,
                            "Date",
                            "invalid_ethiopian_date",
                            f"Row {r}: {exc} Not checked for clashes.",
                        )

            # Time (Ethiopian clock)
            start_min: int | None = None
            slot_code = ""
            slot_label = ""
            time_display = ""
            try:
                start_min, t_warn = _parse_clock_cell(raw_time, use_ethiopian=use_ethiopian_clock)
                if t_warn:
                    add_issue("warning", r, "Time", "ambiguous_time", f"Row {r}: {t_warn}")
                if start_min is not None:
                    eth_t = format_ethiopian_clock(start_min)
                    slot_code = f"T_{eth_t.replace(':', '')}"
                    slot_label = f"{eth_t} EC"
                    time_display = eth_t
                else:
                    if unchecked_reason is None:
                        unchecked_reason = "Time is blank"
                    add_issue("error", r, "Time", "missing_time", f"Row {r}: Time is blank.")
            except ValueError as exc:
                if unchecked_reason is None:
                    unchecked_reason = str(exc)
                add_issue("error", r, "Time", "invalid_time", f"Row {r}: {exc}")

            if room_code == "UNKNOWN" and unchecked_reason is None:
                unchecked_reason = "Room is blank"

            parsed_rows.append(
                {
                    "row": r,
                    "department": dept,
                    "year": year_val,
                    "sem": sem_val,
                    "sec_raw": sec_raw,
                    "sec_code": sec_code,
                    "sec_display": sec_display,
                    "human_section": human_sec,
                    "sec_enroll": sec_enroll,
                    "course_code": course_code or f"ROW-{r}",
                    "course_title": course_title or course_code or f"Row {r}",
                    "day_label": day_label,
                    "eth_date": eth_date,
                    "date_valid": date_valid,
                    "from_excel_datetime": from_excel_datetime,
                    "raw_date_display": raw_date_display,
                    "unchecked_reason": unchecked_reason,
                    "slot_code": slot_code,
                    "slot_label": slot_label,
                    "time_display": time_display,
                    "start_minute": start_min,
                    "room_code": room_code,
                    "room_disp": room_disp,
                    "room_cap": room_cap,
                    "room_bldg": room_bldg,
                }
            )

        # Determine the schedule's Ethiopian year (dominant valid year, tie-break with expected_year)
        schedule_year: int | None = None
        if valid_years:
            max_cnt = max(valid_years.values())
            top_years = sorted(y for y, cnt in valid_years.items() if cnt == max_cnt)
            if expected_year is not None and expected_year in top_years:
                schedule_year = expected_year
            else:
                schedule_year = top_years[0]
        else:
            schedule_year = expected_year

        # Any row whose year differs from the schedule's year is an ERROR and excluded from clash checks
        valid_months: Counter[int] = Counter()
        for item in parsed_rows:
            if not item["date_valid"] or item["eth_date"] is None:
                continue
            ed = item["eth_date"]
            if schedule_year is not None and ed.year != schedule_year:
                item["date_valid"] = False
                item["day_label"] = None
                item["from_excel_datetime"] = False
                item["unchecked_reason"] = f"Year {ed.year} does not match schedule year {schedule_year}"
                add_issue(
                    "error",
                    item["row"],
                    "Date",
                    "wrong_schedule_year",
                    f"Row {item['row']}: Date '{item['raw_date_display']}' has year {ed.year}, "
                    f"which does not match the schedule's year ({schedule_year}). Not checked for clashes.",
                )
            else:
                valid_months[ed.month] += 1
                if ethiopian_weekday(ed) == "Sunday" and not (
                    item["slot_code"] and item["room_code"] != "UNKNOWN"
                ):
                    add_issue(
                        "error",
                        item["row"],
                        "Date",
                        "sunday_exam",
                        f"Row {item['row']}: Date '{item['day_label']}' falls on a Sunday; "
                        "Sunday exams are not allowed (Saturday is allowed).",
                    )

        # Dates outside the exam period (explicit bounds when provided, else dominant month / window)
        dominant_month = valid_months.most_common(1)[0][0] if valid_months else None
        if period_start_ed is not None or period_end_ed is not None:
            bounds_lbl = (
                f"{format_ethiopian_short(period_start_ed) if period_start_ed else '…'} to "
                f"{format_ethiopian_short(period_end_ed) if period_end_ed else '…'}"
            )
            for item in parsed_rows:
                if not item["date_valid"] or item["eth_date"] is None:
                    continue
                ed = item["eth_date"]
                if (period_start_ed is not None and ethiopian_days_between(period_start_ed, ed) < 0) or (
                    period_end_ed is not None and ethiopian_days_between(ed, period_end_ed) < 0
                ):
                    add_issue(
                        "error",
                        item["row"],
                        "Date",
                        "date_outside_exam_period",
                        f"Row {item['row']} ({item['human_section']}, {item['course_code']}): "
                        f"Date '{item['day_label']}' is outside the exam period ({bounds_lbl}).",
                    )
        elif dominant_month is not None and valid_months[dominant_month] >= 3:
            dom_name = ETHIOPIAN_MONTHS_EN[dominant_month - 1]
            in_dom_jdns = sorted(
                ethiopian_to_jdn(item["eth_date"])
                for item in parsed_rows
                if item["date_valid"]
                and item["eth_date"] is not None
                and item["eth_date"].month == dominant_month
            )
            dom_min_jdn = in_dom_jdns[0] if in_dom_jdns else None
            dom_max_jdn = in_dom_jdns[-1] if in_dom_jdns else None
            for item in parsed_rows:
                if not item["date_valid"] or item["eth_date"] is None:
                    continue
                ed = item["eth_date"]
                jdn = ethiopian_to_jdn(ed)
                if ed.month != dominant_month:
                    row_m_name = ETHIOPIAN_MONTHS_EN[ed.month - 1]
                    if kind == "final":
                        add_issue(
                            "error",
                            item["row"],
                            "Date",
                            "date_outside_exam_period",
                            f"Row {item['row']} ({item['human_section']}, {item['course_code']}): "
                            f"Date '{item['day_label']}' ({row_m_name}, month {ed.month}) is outside "
                            f"the main exam period ({dom_name}, month {dominant_month}).",
                        )
                    else:
                        add_issue(
                            "warning",
                            item["row"],
                            "Date",
                            "off_month_date",
                            f"Row {item['row']}: Unusual month — date '{item['day_label']}' is in "
                            f"{row_m_name} (month {ed.month}), while most of the sheet is in "
                            f"{dom_name} (month {dominant_month}).",
                        )
                elif (
                    kind == "final"
                    and dom_min_jdn is not None
                    and dom_max_jdn is not None
                    and (dom_max_jdn - dom_min_jdn) > 25
                ):
                    med_jdn = in_dom_jdns[len(in_dom_jdns) // 2]
                    if abs(jdn - med_jdn) > 21:
                        add_issue(
                            "error",
                            item["row"],
                            "Date",
                            "date_outside_exam_period",
                            f"Row {item['row']} ({item['human_section']}, {item['course_code']}): "
                            f"Date '{item['day_label']}' is more than 3 weeks away from the main exam window.",
                        )

        # Unusual exam time per program+year (with year default; 4:00 exception-only)
        if (kind == "final" or bool(program_year_usual_slots)) and (
            year_usual_slots or program_year_usual_slots
        ):
            for item in parsed_rows:
                if item["start_minute"] is None:
                    continue
                yr = item["year"]
                dept_name = str(item.get("department") or "").strip()
                t_disp = item["time_display"]
                is_exc_4 = int(item["start_minute"]) == EXCEPTION_ONLY_START_MINUTE
                sec_stub = ExamSection(
                    code=item["sec_code"],
                    program=dept_name,
                    year=int(yr) if yr is not None else 0,
                    enrollment=1,
                    display_name=item["sec_display"],
                    row=item["row"],
                    department=dept_name,
                )
                usual_spec = usual_time_for_section(
                    sec_stub,
                    year_usual_slots,
                    program_year_usual_slots,
                )
                usual_min = (
                    parse_clock_spec(usual_spec, use_ethiopian_clock=use_ethiopian_clock)
                    if usual_spec
                    else None
                )
                if is_exc_4:
                    usual_note = (
                        f" (usual for {item['human_section']} is {usual_spec})"
                        if usual_spec
                        else ""
                    )
                    add_issue(
                        "warning",
                        item["row"],
                        "Time",
                        "unusual_time",
                        f"Row {item['row']} ({item['human_section']}, {item['course_code']}): "
                        f"Time {t_disp} is an exception-only slot{usual_note}.",
                    )
                elif usual_min is not None and int(item["start_minute"]) != usual_min:
                    add_issue(
                        "warning",
                        item["row"],
                        "Time",
                        "unusual_time",
                        f"Row {item['row']} ({item['human_section']}, {item['course_code']}): "
                        f"Unusual time {t_disp} for {_ordinal(yr)} year {dept_name} "
                        f"(usual time is {usual_spec})."
                        if dept_name
                        else f"Row {item['row']} ({item['human_section']}, {item['course_code']}): "
                        f"Unusual time {t_disp} for {_ordinal(yr)} year (usual time is {usual_spec}).",
                    )

        # Collapse repeated Excel-datetime formatting warnings into ONE summary line
        excel_datetime_rows = sorted(
            item["row"]
            for item in parsed_rows
            if item["date_valid"] and item["from_excel_datetime"]
        )
        if excel_datetime_rows:
            add_issue(
                "warning",
                excel_datetime_rows[0],
                "Date",
                "excel_swapped_date",
                f"{len(excel_datetime_rows)} row(s) stored Date as an Excel datetime instead of text "
                f"(month and day were unswapped for clash checks). Save dates as text.",
                rows=excel_datetime_rows,
                count=len(excel_datetime_rows),
            )

        # Order: errors first, then unusual values/other warnings, then collapsed datetime format summary
        issues.sort(
            key=lambda i: (
                0 if i["severity"] == "error" else 1,
                1 if i["kind"] == "excel_swapped_date" else 0,
                i["row"],
            )
        )

        # Build in-memory ExamImportData & ExamPlacements (ONLY rows with valid date, time, and room)
        days_ordered: list[str] = []
        seen_d: set[str] = set()
        slots_by_code: dict[str, ExamSlot] = {}
        rooms_in_mem: dict[str, ExamRoom] = {}
        secs_in_mem: dict[str, ExamSection] = {}
        exam_items: list[ExamItem] = []
        placements: list[ExamPlacement] = []
        row_by_exam_code: dict[str, int] = {}
        item_by_exam_code: dict[str, dict[str, Any]] = {}
        room_display_by_key: dict[str, str] = {}
        slot_time_by_key: dict[str, str] = {}
        section_display_by_key: dict[str, str] = {}
        unchecked_rows: list[dict[str, Any]] = []

        for item in parsed_rows:
            if not (item["date_valid"] and item["day_label"] and item["slot_code"] and item["room_code"] != "UNKNOWN"):
                unchecked_rows.append(
                    {
                        "row": item["row"],
                        "section": item["human_section"],
                        "course_code": item["course_code"],
                        "course_title": item["course_title"],
                        "raw_date": item["raw_date_display"],
                        "reason": item["unchecked_reason"] or "Invalid date, time, or room",
                    }
                )
                continue

            if normalize_key(item["day_label"]) not in seen_d:
                seen_d.add(normalize_key(item["day_label"]))
                days_ordered.append(item["day_label"])
            sk_slot = normalize_key(item["slot_code"])
            if sk_slot not in slots_by_code:
                slots_by_code[sk_slot] = ExamSlot(
                    code=item["slot_code"],
                    label=item["time_display"],
                    order=item["start_minute"] or 0,
                    row=item["row"],
                    start_minute=item["start_minute"],
                    duration_minutes=effective_duration,
                )
                slot_time_by_key[sk_slot] = item["time_display"]
            rk = normalize_key(item["room_code"])
            if rk not in rooms_in_mem:
                rooms_in_mem[rk] = ExamRoom(
                    code=item["room_code"],
                    building=item["room_bldg"],
                    capacity=item["room_cap"],
                    row=item["row"],
                )
                room_display_by_key[rk] = item["room_disp"]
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
                section_display_by_key[sk] = item["sec_display"]

            ex_code = f"R{item['row']}-{item['sec_code']}-{item['course_code']}"
            row_by_exam_code[ex_code] = item["row"]
            item_by_exam_code[ex_code] = item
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
                title=(
                    "Imported BDU Final Exam Schedule"
                    if kind == "final"
                    else "Imported BDU Mid-Exam Schedule"
                ),
                exam_kind=kind,
                exam_days=tuple(days_ordered),
                exam_duration_minutes=effective_duration,
                min_rest_days=1 if kind == "final" else 0,
                min_rest_days_hard=(kind == "final"),
                use_ethiopian_clock=use_ethiopian_clock,
                year_usual_slots=(),  # time checks already reported cleanly in issues[] above
            ),
            slots=slots_sorted,
            rooms=rooms_in_mem,
            sections=secs_in_mem,
            invigilators={},
            exams=tuple(exam_items),
        )
        report = validate_exams(exam_data, tuple(placements))

        def _humanize_violation(v_kind: str, raw_msg: str, refs: list[dict[str, Any]]) -> str:
            if v_kind == "room_clash" and refs:
                r0 = refs[0]
                names = "; ".join(_human_exam_ref(x) for x in refs)
                return (
                    f"Room {r0['room_disp']} is double-booked on {r0['day_label']} "
                    f"at {r0['time_display']}: {names}."
                )
            if v_kind == "room_time_overlap" and len(refs) >= 2:
                a, b = refs[0], refs[1]
                return (
                    f"Room {a['room_disp']} has overlapping exams on {a['day_label']}: "
                    f"{_human_exam_ref(a)} ({a['time_display']}) and "
                    f"{_human_exam_ref(b)} ({b['time_display']})."
                )
            if v_kind == "section_daily_limit" and refs:
                r0 = refs[0]
                names = "; ".join(_human_exam_ref(x) for x in refs)
                return (
                    f"{r0['sec_display']} has {len(refs)} exams on {r0['day_label']} "
                    f"({names}); at most one exam per section per day is allowed."
                )
            if v_kind == "min_rest_days" and len(refs) >= 2:
                a, b = refs[0], refs[1]
                return (
                    f"{a['sec_display']} has no free rest day between "
                    f"{_human_exam_ref(a)} ({a['day_label']}) and "
                    f"{_human_exam_ref(b)} ({b['day_label']}); finals require at least 1 free day."
                )
            if v_kind == "sunday_exam" and refs:
                r0 = refs[0]
                return (
                    f"Date '{r0['day_label']}' falls on a Sunday ({_human_exam_ref(r0)}); "
                    "Sunday exams are not allowed (Saturday is allowed)."
                )
            # Fallback sanitizer: strip internal exam/slot/room/section codes
            msg = raw_msg
            for code in sorted(item_by_exam_code, key=len, reverse=True):
                if code in msg:
                    msg = msg.replace(code, _human_exam_ref(item_by_exam_code[code]))
            for sk_slot, t_disp in sorted(slot_time_by_key.items(), key=lambda kv: len(kv[0]), reverse=True):
                msg = re.sub(rf"\b{re.escape(sk_slot)}\b", t_disp, msg, flags=re.IGNORECASE)
            for rk_key, r_disp in sorted(room_display_by_key.items(), key=lambda kv: len(kv[0]), reverse=True):
                msg = re.sub(rf"'{re.escape(rk_key)}'", r_disp, msg, flags=re.IGNORECASE)
            for sk_sec, s_disp in sorted(section_display_by_key.items(), key=lambda kv: len(kv[0]), reverse=True):
                msg = re.sub(rf"'{re.escape(sk_sec)}'", s_disp, msg, flags=re.IGNORECASE)
            return msg

        # Enrich each validator violation with exact Excel row references & plain-language text
        enriched_violations: list[dict[str, Any]] = []
        for v in report.violations:
            matched_items = sorted(
                (item for code, item in item_by_exam_code.items() if code in v.message),
                key=lambda x: x["row"],
            )
            referenced_rows = sorted({it["row"] for it in matched_items})
            enriched_violations.append(
                {
                    "kind": v.kind,
                    "rule_label": rule_label(v.kind),
                    "message": _humanize_violation(v.kind, v.message, matched_items),
                    "rows": referenced_rows,
                }
            )

        room_capacity_checked = (
            len(suggested_sections) == 0 and len(suggested_rooms) == 0 and len(term_rooms) > 0
        )
        room_capacity_note = (
            None
            if room_capacity_checked
            else "Room capacity was not checked because one or more sections or rooms in this sheet are not registered in this term."
        )

        return {
            "ok": len(enriched_violations) == 0 and not any(i["severity"] == "error" for i in issues),
            "exam_kind": kind,
            "rows_parsed": len(parsed_rows),
            "schedule_year": schedule_year,
            "exam_duration_minutes": effective_duration,
            "issues": issues,
            "violations": enriched_violations,
            "unchecked_rows": unchecked_rows,
            "excel_datetime_rows": excel_datetime_rows,
            "room_capacity_checked": room_capacity_checked,
            "room_capacity_note": room_capacity_note,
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
        "fixed_slot",
        "exception_slot_unapproved",
        "year_usual_time",
        "unusual_time",
        "date_outside_exam_period",
        "sunday_exam",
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

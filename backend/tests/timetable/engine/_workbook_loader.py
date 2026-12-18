"""Test-only helper to load a BDU sample Excel workbook into engine dataclasses.

Kept inside tests/ so that backend/app/modules/timetable/engine/ has zero
openpyxl dependency; the production importer lands in T4 using the core
preview-then-commit import framework.
"""

from __future__ import annotations

import re
from datetime import datetime, time
from pathlib import Path

from openpyxl import load_workbook

from app.modules.timetable.engine.keys import normalize_key
from app.modules.timetable.engine.models import (
    Course,
    ImportData,
    Room,
    Section,
    Session,
    Settings,
    Teacher,
    TimeBlock,
)

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _as_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = _text(value)
    if not text:
        return None
    return int(float(text))


def _as_bool(value: object, default: bool = False) -> bool:
    text = _text(value).casefold()
    if not text:
        return default
    if text in {"yes", "true", "1", "on"}:
        return True
    if text in {"no", "false", "0", "off"}:
        return False
    return default


def _as_minutes(value: object) -> int:
    if isinstance(value, datetime):
        value = value.time()
    if isinstance(value, time):
        return value.hour * 60 + value.minute
    if isinstance(value, float) and 0 <= value < 1:
        return int(round(value * 24 * 60)) % (24 * 60)
    match = _TIME_RE.fullmatch(_text(value))
    if not match:
        raise ValueError(f"Invalid time value: {value!r}")
    return int(match.group(1)) * 60 + int(match.group(2))


def _split_list(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    return tuple(part.strip() for part in str(value).split(",") if part.strip())


def _sheet_rows(wb, name: str) -> tuple[dict[str, int], list[tuple[int, tuple[object, ...]]]]:
    ws = wb[name]
    raw = list(ws.iter_rows(values_only=True))
    headers = {
        normalize_key(_text(cell)): idx
        for idx, cell in enumerate(raw[0])
        if _text(cell)
    }
    rows = [
        (row_num, row)
        for row_num, row in enumerate(raw[1:], start=2)
        if any(_text(c) for c in row)
    ]
    return headers, rows


def _cell(headers: dict[str, int], row: tuple[object, ...], col: str) -> object:
    idx = headers.get(normalize_key(col))
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def load_sample_workbook(path: Path) -> ImportData:
    wb = load_workbook(path, data_only=True)

    # Settings
    h, rows = _sheet_rows(wb, "Settings")
    kv = {
        normalize_key(_text(_cell(h, r, "key"))): _cell(h, r, "value")
        for _, r in rows
    }
    working_days = tuple(int(d) for d in _split_list(kv.get("working_days", "1,2,3,4,5")))
    settings = Settings(
        title=_text(kv.get("title", "")),
        working_days=working_days,
        solver_time_limit_seconds=_as_int(kv.get("solver_time_limit_seconds")) or 120,
        ethiopian_time_labels=_as_bool(kv.get("ethiopian_time_labels"), False),
        band_mode=_as_bool(kv.get("band_mode"), False),
        w_gap=_as_int(kv["w_gap"]) if "w_gap" in kv and _text(kv["w_gap"]) else 10,
        w_day_length=_as_int(kv["w_day_length"]) if "w_day_length" in kv and _text(kv["w_day_length"]) else 1,
        w_home_room=_as_int(kv["w_home_room"]) if "w_home_room" in kv and _text(kv["w_home_room"]) else 120,
        w_afternoon=_as_int(kv["w_afternoon"]) if "w_afternoon" in kv and _text(kv["w_afternoon"]) else 20,
        w_start=_as_int(kv["w_start"]) if "w_start" in kv and _text(kv["w_start"]) else 8,
        one_lab_per_half_day=_as_bool(kv.get("one_lab_per_half_day"), True),
        random_seed=_as_int(kv.get("random_seed")),
        w_extra_room=_as_int(kv["w_extra_room"]) if "w_extra_room" in kv and _text(kv["w_extra_room"]) else 80,
        w_room_switch=_as_int(kv["w_room_switch"]) if "w_room_switch" in kv and _text(kv["w_room_switch"]) else 60,
    )

    # TimeBlocks
    h, rows = _sheet_rows(wb, "TimeBlocks")
    time_blocks = tuple(
        TimeBlock(
            code=_text(_cell(h, r, "code")),
            start=_as_minutes(_cell(h, r, "start")),
            end=_as_minutes(_cell(h, r, "end")),
            kind=_text(_cell(h, r, "kind")).casefold(),
            row=row_num,
            band=_as_int(_cell(h, r, "band")),
            label=_text(_cell(h, r, "label")),
        )
        for row_num, r in rows
    )

    # Teachers
    h, rows = _sheet_rows(wb, "Teachers")
    teachers: dict[str, Teacher] = {}
    for row_num, r in rows:
        name = _text(_cell(h, r, "name"))
        avail_days_raw = _split_list(_cell(h, r, "available_days"))
        avail_days = tuple(int(d) for d in avail_days_raw) if avail_days_raw else working_days
        from_raw = _cell(h, r, "available_from")
        to_raw = _cell(h, r, "available_to")
        teachers[normalize_key(name)] = Teacher(
            name=name,
            title=_text(_cell(h, r, "title")),
            available_days=avail_days,
            available_from=_as_minutes(from_raw) if _text(from_raw) else None,
            available_to=_as_minutes(to_raw) if _text(to_raw) else None,
            max_minutes_per_day=_as_int(_cell(h, r, "max_minutes_per_day")),
            max_minutes_per_week=_as_int(_cell(h, r, "max_minutes_per_week")),
            row=row_num,
        )

    # Rooms
    h, rows = _sheet_rows(wb, "Rooms")
    rooms: dict[str, Room] = {}
    for row_num, r in rows:
        code = _text(_cell(h, r, "code"))
        rooms[normalize_key(code)] = Room(
            code=code,
            building=_text(_cell(h, r, "building")),
            capacity=_as_int(_cell(h, r, "capacity")) or 0,
            room_type=_text(_cell(h, r, "room_type")),
            features=_split_list(_cell(h, r, "features")),
            row=row_num,
            display_name=_text(_cell(h, r, "display_name")),
        )

    # Sections
    h, rows = _sheet_rows(wb, "Sections")
    sections: dict[str, Section] = {}
    for row_num, r in rows:
        code = _text(_cell(h, r, "code"))
        sections[normalize_key(code)] = Section(
            code=code,
            program=_text(_cell(h, r, "program")),
            department=_text(_cell(h, r, "department")),
            year=_as_int(_cell(h, r, "year")) or 0,
            enrollment=_as_int(_cell(h, r, "enrollment")) or 0,
            group1_enrollment=_as_int(_cell(h, r, "group1_enrollment")) or 0,
            group2_enrollment=_as_int(_cell(h, r, "group2_enrollment")) or 0,
            row=row_num,
            display_name=_text(_cell(h, r, "display_name")),
            home_room=_text(_cell(h, r, "home_room")),
        )

    # Courses
    h, rows = _sheet_rows(wb, "Courses")
    courses: dict[str, Course] = {}
    for row_num, r in rows:
        code = _text(_cell(h, r, "code"))
        courses[normalize_key(code)] = Course(
            code=code,
            name=_text(_cell(h, r, "name")),
            credits=_as_int(_cell(h, r, "credits")),
            row=row_num,
        )

    # Sessions
    h, rows = _sheet_rows(wb, "Sessions")
    sessions: list[Session] = []
    for row_num, r in rows:
        group_val = _text(_cell(h, r, "group")) or None
        sessions.append(
            Session(
                code=_text(_cell(h, r, "code")),
                course_code=_text(_cell(h, r, "course_code")),
                name=_text(_cell(h, r, "name")),
                session_type=_text(_cell(h, r, "session_type")).casefold(),
                weekly_frequency=_as_int(_cell(h, r, "weekly_frequency")) or 1,
                consecutive_periods=_as_int(_cell(h, r, "consecutive_periods")) or 1,
                scope=_text(_cell(h, r, "scope")).casefold(),
                section_codes=_split_list(_cell(h, r, "section_codes")),
                group=group_val,
                teachers=_split_list(_cell(h, r, "teachers")),
                min_capacity=_as_int(_cell(h, r, "min_capacity")) or 0,
                required_room_type=_text(_cell(h, r, "required_room_type")),
                required_features=_split_list(_cell(h, r, "required_features")),
                row=row_num,
                pair_key=_text(_cell(h, r, "pair_key")),
            )
        )

    return ImportData(
        settings=settings,
        time_blocks=time_blocks,
        teachers=teachers,
        rooms=rooms,
        sections=sections,
        courses=courses,
        sessions=tuple(sessions),
    )

"""Officer-facing display formatting for timetable API responses.

Keeps engine and validator behavior/messages untouched while providing
plain-language rule labels, Ethiopian clock time ranges, day names, and
human-readable placement descriptors for the web dashboard.
"""

from __future__ import annotations

import re
from typing import Any

from .engine.keys import normalize_key
from .engine.models import ImportData, Placement
from .engine.rules import day_name
from .export import _course_name, _room_display, _section_display_name, _short_type
from .layout import block_label

RULE_LABELS: dict[str, str] = {
    # Class validator (18 kinds)
    "teacher_clash": "Instructor double-booked",
    "room_clash": "Room double-booked",
    "group_clash": "Student group clash",
    "lunch": "Overlaps lunch break",
    "day": "Invalid teaching day",
    "block": "Not enough consecutive periods",
    "room": "Unknown room",
    "room_capacity": "Room capacity too small",
    "room_type": "Wrong room type",
    "room_feature": "Missing room equipment",
    "availability": "Instructor unavailable",
    "workload": "Instructor workload exceeded",
    "occurrence": "Missing or extra weekly session",
    "repeated_day": "Repeated on the same day",
    "unknown_session": "Unknown course session",
    "band": "Outside allowed teaching band",
    "pair": "Lab pair must stay together",
    "lab_mix": "Only one lab allowed per half-day",
    # Exam validator (additional kinds)
    "unknown_exam": "Unknown exam",
    "unknown_section": "Unknown section",
    "unknown_invigilator": "Unknown invigilator",
    "slot": "Invalid exam slot",
    "room_time_overlap": "Room time overlap",
    "invigilator_time_overlap": "Invigilator time overlap",
    "allowed_slot": "Exam placed outside allowed shift",
    "fixed_slot": "Exam moved from pinned date/shift",
    "min_rest_days": "Insufficient rest days between exams",
    "section_daily_limit": "Section exceeds daily exam limit",
    "common_course_sync": "Common-course exams not synchronized",
    "invigilator_clash": "Invigilator double-booked",
    "invigilator_availability": "Invigilator unavailable",
    # Aliases used in legacy/custom messages
    "lunch_overlap": "Overlaps lunch break",
}

DEFAULT_ETHIOPIAN_BY_START: dict[int, tuple[str, str]] = {
    480: ("2:00", "2:50"),
    540: ("2:55", "3:45"),
    600: ("3:50", "4:30"),
    660: ("4:35", "5:25"),
    720: ("5:30", "6:20"),
    780: ("6:30", "7:30"),
    840: ("7:35", "8:25"),
    900: ("8:30", "9:20"),
    960: ("9:25", "10:15"),
    1020: ("10:20", "11:10"),
    1080: ("11:15", "12:05"),
}

DEFAULT_ETHIOPIAN_BY_BLOCK: dict[str, str] = {
    "P1": "2:00-2:50",
    "P2": "2:55-3:45",
    "P3": "3:50-4:30",
    "P4": "4:35-5:25",
    "P5": "5:30-6:20",
    "LUNCH": "6:30-7:30",
    "P6": "7:35-8:25",
    "P7": "8:30-9:20",
    "P8": "9:25-10:15",
    "P9": "10:20-11:10",
    "P10": "11:15-12:05",
}

_WESTERN_RANGE_RE = re.compile(r"\b(\d{2}):(\d{2})\s*[-–]\s*(\d{2}):(\d{2})\b")
_DAY_NUM_RE = re.compile(r"\bDay\s+([1-6])\b")
_BLOCK_CODE_RE = re.compile(r"\b(P(?:10|[1-9]))\b")


def rule_label(kind: str) -> str:
    """Return a plain-language officer label for a validator rule kind."""
    norm = kind.strip().casefold()
    if norm in RULE_LABELS:
        return RULE_LABELS[norm]
    return norm.replace("_", " ").capitalize()


def format_time_range(data: ImportData | None, start_min: int, end_min: int) -> str:
    """Format a (start, end) minute range as an Ethiopian clock string (e.g. '2:00-3:45 EC')."""
    if data is not None:
        start_blk = next((b for b in data.time_blocks if b.start == start_min), None)
        end_blk = next((b for b in data.time_blocks if b.end == end_min), None)
        if start_blk is not None and end_blk is not None:
            s_lbl = block_label(data, start_blk)
            e_lbl = block_label(data, end_blk)
            if start_blk == end_blk:
                return f"{s_lbl} EC"
            s_part = s_lbl.split("-")[0]
            e_part = e_lbl.split("-")[-1]
            return f"{s_part}-{e_part} EC"
    start_pair = DEFAULT_ETHIOPIAN_BY_START.get(start_min)
    end_pair = DEFAULT_ETHIOPIAN_BY_START.get(end_min - 60)
    if start_pair and end_pair:
        return f"{start_pair[0]}-{end_pair[1]} EC"
    return f"{start_min // 60:02d}:{start_min % 60:02d}-{end_min // 60:02d}:{end_min % 60:02d}"


def format_day_time(data: ImportData | None, day: int, start_min: int, end_min: int) -> str:
    return f"{day_name(day)}, {format_time_range(data, start_min, end_min)}"


def format_violation_message(raw_message: str, data: ImportData | None = None) -> str:
    """Translate Western time ranges, 'Day N', and 'P#' tokens into Ethiopian clock & day names."""
    text = raw_message

    def _replace_range(match: re.Match[str]) -> str:
        sh, sm, eh, em = (int(match.group(i)) for i in range(1, 5))
        s_min = sh * 60 + sm
        e_min = eh * 60 + em
        if 480 <= s_min <= 1140 and 480 <= e_min <= 1200 and e_min > s_min:
            return format_time_range(data, s_min, e_min)
        return match.group(0)

    text = _WESTERN_RANGE_RE.sub(_replace_range, text)
    text = _DAY_NUM_RE.sub(lambda m: day_name(int(m.group(1))), text)

    block_map = dict(DEFAULT_ETHIOPIAN_BY_BLOCK)
    if data is not None:
        for b in data.time_blocks:
            block_map[b.code.upper()] = block_label(data, b)

    text = _BLOCK_CODE_RE.sub(
        lambda m: f"{block_map[m.group(1).upper()]} EC" if m.group(1).upper() in block_map else m.group(0),
        text,
    )
    return text


def format_violation(
    kind: str,
    message: str,
    data: ImportData | None = None,
    *,
    schedule_type: str = "class",
) -> dict[str, str]:
    display_msg = (
        message
        if schedule_type == "exam"
        else format_violation_message(message, data)
    )
    return {
        "kind": kind,
        "rule_label": rule_label(kind),
        "message": message,
        "display_message": display_msg,
    }


def _session_descriptor(data: ImportData, session_code: str) -> str:
    session = next(
        (s for s in data.sessions if normalize_key(s.code) == normalize_key(session_code)),
        None,
    )
    if session is None:
        return session_code
    course = _course_name(data, session)
    stype = _short_type(session)
    parts = [stype]
    if session.scope == "group" and session.group:
        parts.append(session.group)
    sections = ", ".join(_section_display_name(data, sc) for sc in session.section_codes)
    if sections:
        parts.append(sections)
    return f"{course} ({', '.join(parts)})"


def enrich_class_placement(placement: Placement, data: ImportData | None) -> dict[str, Any]:
    """Return placement dict preserving legacy keys plus officer display metadata."""
    base: dict[str, Any] = {
        "session_code": placement.session_code,
        "occurrence": placement.occurrence,
        "day": placement.day,
        "start": placement.start,
        "end": placement.end,
        "room_code": placement.room_code,
    }
    if data is None:
        return base

    session = next(
        (s for s in data.sessions if normalize_key(s.code) == normalize_key(placement.session_code)),
        None,
    )
    course_name = _course_name(data, session) if session else placement.session_code
    session_type = _short_type(session) if session else ""
    group = session.group if (session and session.scope == "group") else None
    sections = [
        _section_display_name(data, sc) for sc in (session.section_codes if session else ())
    ]
    teachers = list(session.teachers) if session else []
    d_name = day_name(placement.day)
    t_label = format_time_range(data, placement.start, placement.end)
    r_display = _room_display(data, placement.room_code)

    tag_parts = [p for p in [session_type, group] if p]
    sec_str = ", ".join(sections)
    meta_parts = [p for p in [" ".join(tag_parts), sec_str, f"{d_name} {t_label}", r_display] if p]
    display_label = f"{course_name} ({' · '.join(meta_parts)})"

    return {
        **base,
        "course_code": session.course_code if session else "",
        "course_name": course_name,
        "session_type": session_type,
        "group": group,
        "pair_key": (session.pair_key or None) if session else None,
        "is_combined": bool(session and len(session.section_codes) > 1),
        "sections": sections,
        "teachers": teachers,
        "day_name": d_name,
        "time_label": t_label,
        "room_display": r_display,
        "display_label": display_label,
    }


def format_lab_pair_move_success(
    data: ImportData,
    primary_code: str,
    partner_code: str,
    day: int,
    primary_start_block: str,
    partner_start_block: str,
    room_code: str,
) -> str:
    sessions = {normalize_key(s.code): s for s in data.sessions}
    primary = sessions.get(normalize_key(primary_code))
    partner = sessions.get(normalize_key(partner_code))
    p_blk = next(
        (b for b in data.time_blocks if normalize_key(b.code) == normalize_key(primary_start_block)),
        None,
    )
    q_blk = next(
        (b for b in data.time_blocks if normalize_key(b.code) == normalize_key(partner_start_block)),
        None,
    )
    if p_blk is not None and q_blk is not None and primary is not None and partner is not None:
        span_start = min(p_blk.start, q_blk.start)
        span_end = max(
            p_blk.start + primary.duration_minutes,
            q_blk.start + partner.duration_minutes,
        )
        when = format_day_time(data, day, span_start, span_end)
    else:
        when = f"{day_name(day)}, {primary_start_block}/{partner_start_block}"
    course = _course_name(data, primary) if primary else primary_code
    sections = (
        ", ".join(_section_display_name(data, sc) for sc in primary.section_codes)
        if primary
        else ""
    )
    sec_part = f", {sections}" if sections else ""
    room = _room_display(data, room_code)
    return f"Moved {course} (G1 & G2 labs{sec_part}) to {when} in {room} (0 violations)."


def format_move_success(
    data: ImportData,
    session_code: str,
    day: int,
    start_block: str,
    room_code: str,
) -> str:
    session = next(
        (s for s in data.sessions if normalize_key(s.code) == normalize_key(session_code)),
        None,
    )
    blk = next(
        (b for b in data.time_blocks if normalize_key(b.code) == normalize_key(start_block)),
        None,
    )
    if blk is not None:
        periods = session.consecutive_periods if session else 1
        when = format_day_time(data, day, blk.start, blk.start + periods * 60)
    else:
        when = f"{day_name(day)}, {start_block}"
    room = _room_display(data, room_code)
    return f"Moved {_session_descriptor(data, session_code)} to {when} in {room} (0 violations)."


def format_swap_success(data: ImportData, first_code: str, second_code: str) -> str:
    return (
        f"Swapped {_session_descriptor(data, first_code)} and "
        f"{_session_descriptor(data, second_code)} (0 violations)."
    )

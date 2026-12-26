"""Officer-facing display formatting for timetable API responses.

Keeps engine and validator behavior/messages untouched while providing
plain-language rule labels, Ethiopian clock time ranges, day names, and
human-readable placement descriptors for the web dashboard.
"""

from __future__ import annotations

import re
from typing import Any

from .engine.exam import ExamImportData
from .engine.keys import normalize_key
from .engine.models import ImportData, Placement
from .engine.rules import day_name
from .export import _course_name, _room_display, _section_display_name, _short_type
from .layout import (
    block_label,
    build_room_display_map,
    duplicate_room_display_names,
    format_room_display,
)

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
    "parallel_lab": "Parallel labs must run at the same time",
    "section_reserved": "Overlaps section reserved slot",
    "external_room_clash": "Room booked by another faculty",
    "external_teacher_clash": "Instructor booked by another faculty",
    "external_invigilator_clash": "Invigilator booked by another faculty",
    # Exam validator (additional kinds)
    "unknown_exam": "Unknown exam",
    "unknown_section": "Unknown section",
    "unknown_invigilator": "Unknown invigilator",
    "slot": "Invalid exam slot",
    "room_time_overlap": "Room time overlap",
    "invigilator_time_overlap": "Invigilator time overlap",
    "allowed_slot": "Exam placed outside allowed shift",
    "fixed_slot": "Exam moved from pinned date/shift",
    "exception_slot_unapproved": "Exception time (4:00) requires officer approval",
    "year_usual_time": "Outside usual exam time for year",
    "unusual_time": "Unusual exam time for year",
    "date_outside_exam_period": "Date outside exam period",
    "sunday_exam": "Sunday exam not allowed",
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
            s_part = re.split(r"[-–]", s_lbl)[0].strip()
            e_part = re.split(r"[-–]", e_lbl)[-1].strip()
            return f"{s_part}-{e_part} EC"
    start_pair = DEFAULT_ETHIOPIAN_BY_START.get(start_min)
    end_pair = DEFAULT_ETHIOPIAN_BY_START.get(end_min - 60)
    if start_pair and end_pair:
        return f"{start_pair[0]}-{end_pair[1]} EC"
    if 360 <= start_min < end_min <= 1140:
        def _to_ec(mins: int) -> str:
            h, m = divmod(mins, 60)
            ec_h = ((h - 6) % 12) or 12
            return f"{ec_h}:{m:02d}"

        return f"{_to_ec(start_min)}-{_to_ec(end_min)} EC"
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


def _exam_descriptor(data: ExamImportData | None, exam_code: str) -> str:
    """Return a human-readable exam label such as 'CS2-DCCN (CS-2A)'."""
    if data is None:
        return exam_code
    target_k = normalize_key(exam_code)
    exam = next((e for e in data.exams if normalize_key(e.code) == target_k), None)
    if exam is None:
        return exam_code
    base = (exam.course_code or exam.course_name or exam.code).strip()
    secs: list[str] = []
    for raw_sec in exam.section_codes:
        sec_obj = data.sections.get(normalize_key(raw_sec))
        secs.append(sec_obj.code if sec_obj is not None else raw_sec.strip())
    secs = [s for s in secs if s]
    return f"{base} ({', '.join(secs)})" if secs else base


def _exam_slot_display(data: ExamImportData | None, slot_code: str) -> str:
    if data is None:
        return slot_code.upper()
    sk = normalize_key(slot_code)
    slot = next((s for s in data.slots if normalize_key(s.code) == sk), None)
    if slot is None:
        return slot_code.upper()
    return (slot.label or slot.code).strip()


def _exam_room_display(data: ExamImportData | None, room_code: str) -> str:
    if data is None:
        return room_code.upper()
    rk = normalize_key(room_code)
    room = data.rooms.get(rk)
    if room is not None:
        return room.code
    return room_code.upper()


def _exam_day_display(data: ExamImportData | None, day_token: str) -> str:
    if data is None:
        return day_token
    dk = normalize_key(day_token)
    for d in data.settings.exam_days:
        if normalize_key(d) == dk:
            return d
    return day_token


def format_exam_violation_display(
    kind: str,
    message: str,
    data: ExamImportData | None = None,
) -> str:
    """Format an exam validator message for officers without altering engine output.

    Preserves exam day labels (never rewrites 'Day 1' to 'Monday').
    Replaces normalized lowercase room/section/invigilator/slot keys and raw
    ``EX-...`` exam codes with canonical human-readable labels.
    """
    text = message

    room_map: dict[str, str] = {}
    section_map: dict[str, str] = {}
    invig_map: dict[str, str] = {}
    slot_map: dict[str, str] = {}
    day_map: dict[str, str] = {}
    group_map: dict[str, str] = {}
    exam_map: dict[str, str] = {}

    if data is not None:
        for rk, room in data.rooms.items():
            room_map[normalize_key(rk)] = room.code
            room_map[normalize_key(room.code)] = room.code
        for sk, sec in data.sections.items():
            section_map[normalize_key(sk)] = sec.code
            section_map[normalize_key(sec.code)] = sec.code
        for ik, inv in data.invigilators.items():
            invig_map[normalize_key(ik)] = inv.name
            invig_map[normalize_key(inv.name)] = inv.name
        for sl in data.slots:
            slot_map[normalize_key(sl.code)] = (sl.label or sl.code).strip()
        for d in data.settings.exam_days:
            day_map[normalize_key(d)] = d
        for ex in data.exams:
            exam_map[ex.code] = _exam_descriptor(data, ex.code)
            if ex.common_group.strip():
                group_map[normalize_key(ex.common_group)] = ex.common_group.strip()

    # 1. Room / Section / Invigilator / Common group quoted keys
    def _rep_room(match: re.Match[str]) -> str:
        raw = match.group(1)
        canonical = room_map.get(normalize_key(raw))
        if canonical:
            return f"Room {canonical}"
        if raw == raw.lower() and any(ch.isalpha() for ch in raw):
            return f"Room {raw.upper()}"
        return f"Room {raw}"

    def _rep_section(match: re.Match[str]) -> str:
        raw = match.group(1)
        canonical = section_map.get(normalize_key(raw))
        if canonical:
            return f"Section {canonical}"
        if raw == raw.lower() and any(ch.isalpha() for ch in raw):
            return f"Section {raw.upper()}"
        return f"Section {raw}"

    def _rep_invig(match: re.Match[str]) -> str:
        raw = match.group(1)
        canonical = invig_map.get(normalize_key(raw))
        return f"Invigilator {canonical}" if canonical else f"Invigilator '{raw}'"

    def _rep_group(match: re.Match[str]) -> str:
        raw = match.group(1)
        canonical = group_map.get(normalize_key(raw))
        if canonical:
            return f"Common exam group {canonical}"
        if raw == raw.lower() and any(ch.isalpha() for ch in raw):
            return f"Common exam group {raw.upper()}"
        return f"Common exam group {raw}"

    text = re.sub(r"\bRoom '([^']+)'", _rep_room, text)
    text = re.sub(r"\bSection '([^']+)'", _rep_section, text)
    text = re.sub(r"\bInvigilator '([^']+)'", _rep_invig, text)
    text = re.sub(r"\bCommon exam group '([^']+)'", _rep_group, text)

    # Also clean "uses room 'xxx'" style references
    text = re.sub(
        r"(\buses room ')([^']+)'",
        lambda m: (
            f"uses room {room_map[normalize_key(m.group(2))]}"
            if normalize_key(m.group(2)) in room_map
            else m.group(0)
        ),
        text,
    )

    # 2. Common-course sync detail: CODE@DAY/SLOT -> CODE on DAY, SLOT_LABEL
    def _rep_at_day_slot(match: re.Match[str]) -> str:
        raw_day = match.group(1)
        raw_slot = match.group(2)
        d_disp = day_map.get(normalize_key(raw_day), raw_day)
        s_disp = slot_map.get(normalize_key(raw_slot), raw_slot.upper())
        return f" on {d_disp}, {s_disp}"

    text = re.sub(r"@([^,;]+)/([^\s,./;)]+)", _rep_at_day_slot, text)

    # 3. "on <day> (<slot>)" -> "on <day>, <slot_label>" (avoids double parentheses)
    def _rep_on_day_slot(match: re.Match[str]) -> str:
        raw_day = match.group(1).strip()
        raw_slot = match.group(2).strip()
        d_disp = day_map.get(normalize_key(raw_day), raw_day)
        s_disp = slot_map.get(normalize_key(raw_slot))
        if s_disp is not None:
            return f"on {d_disp}, {s_disp}"
        # Fallback for unknown slot code when data is absent (e.g. "(s3)" -> "S3")
        if re.fullmatch(r"[A-Za-z0-9_-]{1,8}", raw_slot) and raw_slot.lower() == raw_slot and re.search(r"\d", raw_slot):
            return f"on {d_disp}, {raw_slot.upper()}"
        return match.group(0)

    text = re.sub(r"\bon\s+([^():,]+?)\s*\(([^()]+)\)", _rep_on_day_slot, text)

    # 4. Quoted slot references: "slot 's3'" -> "slot Afternoon (8:00-9:30 EC)"
    def _rep_slot_quoted(match: re.Match[str]) -> str:
        prefix, raw_slot = match.group(1), match.group(2)
        s_disp = slot_map.get(normalize_key(raw_slot))
        if s_disp is not None:
            return f"{prefix}{s_disp}"
        if re.fullmatch(r"[A-Za-z0-9_-]{1,8}", raw_slot) and raw_slot.lower() == raw_slot and re.search(r"\d", raw_slot):
            return f"{prefix}{raw_slot.upper()}"
        return match.group(0)

    text = re.sub(r"(\bslot\s+)'([^']+)'", _rep_slot_quoted, text)

    # 5. Standalone parenthesized slot codes like "(s3)" or "(S3)"
    def _rep_paren_slot(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        s_disp = slot_map.get(normalize_key(inner))
        if s_disp is not None:
            return f"({s_disp})"
        if re.fullmatch(r"[a-z]+\d+", inner):
            return f"({inner.upper()})"
        return match.group(0)

    text = re.sub(r"\(([^()]+)\)", _rep_paren_slot, text)

    # 6. Replace "allowed shift(s) (S1, S2)" tokens with human slot labels
    def _rep_allowed_list(match: re.Match[str]) -> str:
        raw_items = [p.strip() for p in match.group(1).split(",") if p.strip()]
        mapped = [slot_map.get(normalize_key(p), p.upper() if re.fullmatch(r"[a-z]+\d+", p) else p) for p in raw_items]
        return f"allowed shift(s) ({', '.join(mapped)})"

    text = re.sub(r"allowed shift\(s\) \(([^)]+)\)", _rep_allowed_list, text)

    # 7. Restore canonical exam day casing inside "on <day>" when present
    if day_map:
        for dk, canonical_day in sorted(day_map.items(), key=lambda kv: len(kv[0]), reverse=True):
            if dk != canonical_day:
                text = re.sub(
                    rf"(?<![A-Za-z0-9]){re.escape(dk)}(?![A-Za-z0-9])",
                    canonical_day,
                    text,
                    flags=re.IGNORECASE,
                )

    # 8. Replace known exam codes (quoted and unquoted), longest first so prefixes never clobber
    for raw_code in sorted(exam_map, key=len, reverse=True):
        label = exam_map[raw_code]
        pat = re.compile(
            rf"'(?i:{re.escape(raw_code)})'|(?<![A-Za-z0-9_-]){re.escape(raw_code)}(?![A-Za-z0-9_-])",
            flags=re.IGNORECASE,
        )
        text = pat.sub(label, text)

    return text


def format_exam_move_success(
    data: ExamImportData,
    exam_code: str,
    day: str,
    slot_code: str,
    room_code: str,
    *,
    move_common_group: bool = False,
) -> str:
    exam_disp = _exam_descriptor(data, exam_code)
    day_disp = _exam_day_display(data, day)
    slot_disp = _exam_slot_display(data, slot_code)
    room_disp = _exam_room_display(data, room_code)
    grp_part = " and common-course group" if move_common_group else ""
    return f"Moved {exam_disp}{grp_part} to {day_disp}, {slot_disp} in {room_disp} (0 violations)."


def format_exam_swap_success(
    data: ExamImportData,
    exam_code_a: str,
    exam_code_b: str,
) -> str:
    return (
        f"Swapped {_exam_descriptor(data, exam_code_a)} and "
        f"{_exam_descriptor(data, exam_code_b)} (0 violations)."
    )


def format_violation(
    kind: str,
    message: str,
    data: ImportData | ExamImportData | None = None,
    *,
    schedule_type: str = "class",
) -> dict[str, str]:
    if schedule_type == "exam":
        exam_data = data if isinstance(data, ExamImportData) else None
        display_msg = format_exam_violation_display(kind, message, exam_data)
    else:
        class_data = data if isinstance(data, ImportData) else None
        display_msg = format_violation_message(message, class_data)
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
        "parallel_lab_key": (session.parallel_lab_key or None) if session else None,
        "teacher_roles": (
            {name: role for name, role in session.teacher_roles}
            if (session and session.teacher_roles)
            else {}
        ),
        "instructor_attends_lab": bool(session.instructor_attends_lab) if session else True,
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

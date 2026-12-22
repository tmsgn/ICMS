"""Independent 11-kind validator for exam placements. Never reads solver variables."""

from __future__ import annotations

from collections import defaultdict

from ..keys import normalize_key
from ..validator import ValidationReport, Violation
from .models import ExamImportData, ExamItem, ExamPlacement

EXAM_VALIDATOR_KINDS = (
    "unknown_exam",
    "unknown_section",
    "unknown_invigilator",
    "occurrence",
    "day",
    "slot",
    "room",
    "room_capacity",
    "room_clash",
    "section_daily_limit",
    "common_course_sync",
    "invigilator_clash",
    "invigilator_availability",
)


def validate_exams(
    data: ExamImportData, placements: tuple[ExamPlacement, ...]
) -> ValidationReport:
    """Independent validator for exam placements. Never reads solver variables."""
    violations: list[Violation] = []

    def add(kind: str, message: str) -> None:
        violations.append(Violation(kind, message))

    exams_by_code = {normalize_key(e.code): e for e in data.exams}
    valid_days = {normalize_key(d): d for d in data.settings.exam_days}
    valid_slots = {normalize_key(s.code): s for s in data.slots}

    by_exam: dict[str, list[ExamPlacement]] = defaultdict(list)
    valid_rows: list[tuple[ExamPlacement, ExamItem]] = []
    for p in placements:
        exam = exams_by_code.get(normalize_key(p.exam_code))
        if exam is None:
            add("unknown_exam", f"Placement refers to unknown exam '{p.exam_code}'.")
            continue
        by_exam[exam.code].append(p)
        valid_rows.append((p, exam))

    for exam in data.exams:
        rows = by_exam.get(exam.code, [])
        if len(rows) != 1:
            add(
                "occurrence",
                f"Exam '{exam.code}' appears {len(rows)} time(s); expected exactly 1.",
            )

    room_usage: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    section_day: dict[tuple[str, str], list[str]] = defaultdict(list)
    invig_usage: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    common_slots: dict[str, list[tuple[str, str, str]]] = defaultdict(list)

    for p, exam in valid_rows:
        dk = normalize_key(p.day)
        sk = normalize_key(p.slot_code)
        rk = normalize_key(p.room_code)
        if dk not in valid_days:
            add("day", f"Exam '{exam.code}' is on unknown exam day '{p.day}'.")
        if sk not in valid_slots:
            add("slot", f"Exam '{exam.code}' uses unknown slot '{p.slot_code}'.")
        room = data.rooms.get(rk)
        if room is None:
            add("room", f"Exam '{exam.code}' uses unknown room '{p.room_code}'.")
        else:
            if room.capacity < exam.min_capacity:
                add(
                    "room_capacity",
                    f"Exam '{exam.code}' uses room '{room.code}' (capacity {room.capacity}) "
                    f"below required {exam.min_capacity}.",
                )
        room_usage[(rk, dk, sk)].append(exam.code)
        for sec in exam.section_codes:
            sk_sec = normalize_key(sec)
            if sk_sec not in data.sections:
                add(
                    "unknown_section",
                    f"Exam '{exam.code}' references unknown section '{sec}'.",
                )
            section_day[(sk_sec, dk)].append(exam.code)
        for inv_name in exam.invigilators:
            ik = normalize_key(inv_name)
            inv = data.invigilators.get(ik)
            if inv is None:
                add(
                    "unknown_invigilator",
                    f"Exam '{exam.code}' references unknown invigilator '{inv_name}'.",
                )
            elif inv.available_days:
                if dk not in {normalize_key(d) for d in inv.available_days}:
                    add(
                        "invigilator_availability",
                        f"Invigilator '{inv.name}' is assigned to '{exam.code}' on "
                        f"unavailable day '{p.day}'.",
                    )
            invig_usage[(ik, dk, sk)].append(exam.code)
        if exam.common_group.strip():
            common_slots[normalize_key(exam.common_group)].append((exam.code, dk, sk))

    for (rk, dk, sk), codes in room_usage.items():
        if len(codes) > 1:
            add(
                "room_clash",
                f"Room '{rk}' is double-booked on {dk} ({sk}): {', '.join(codes)}.",
            )
    for (sec_k, dk), codes in section_day.items():
        if len(codes) > 1:
            add(
                "section_daily_limit",
                f"Section '{sec_k}' has {len(codes)} exams on {dk} ({', '.join(codes)}); "
                "at most one exam per section per day is allowed.",
            )
    for (ik, dk, sk), codes in invig_usage.items():
        if len(codes) > 1:
            add(
                "invigilator_clash",
                f"Invigilator '{ik}' is double-booked on {dk} ({sk}): {', '.join(codes)}.",
            )
    for group_k, entries in common_slots.items():
        distinct = {(dk, sk) for _code, dk, sk in entries}
        if len(distinct) > 1:
            detail = ", ".join(f"{c}@{d}/{s}" for c, d, s in entries)
            add(
                "common_course_sync",
                f"Common exam group '{group_k}' does not share one date & time: {detail}.",
            )

    return ValidationReport(tuple(violations))

"""Independent exam placement validator (23 rule kinds). Never reads solver variables."""

from __future__ import annotations

from collections import defaultdict

from ..ethiopian import ethiopian_weekday, try_parse_ethiopian_date
from ..keys import normalize_key
from ..validator import ValidationReport, Violation
from .models import (
    ExamExternalBooking,
    ExamImportData,
    ExamItem,
    ExamPlacement,
    ExamSlot,
    effective_exam_capacity,
    effective_exam_days,
    exam_day_positions,
    is_early_exam_date,
    resolve_exam_slot_policy,
    same_exam_day,
    slot_display_clock,
    slot_is_exception_only,
    slot_matches_spec,
    slot_time_window,
    slots_overlap,
)

EXAM_VALIDATOR_KINDS = (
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
    "external_room_clash",
    "external_invigilator_clash",
)


def _canonical_exam_day_key(raw: str) -> str:
    ed = try_parse_ethiopian_date(raw)
    if ed is not None:
        return f"eth:{ed.year}-{ed.month}-{ed.day}"
    return normalize_key(raw)


def _booking_overlaps_slot(
    booking: ExamExternalBooking, slot: ExamSlot | None, default_dur: int
) -> bool:
    if booking.start_minute >= 0 and booking.end_minute > booking.start_minute:
        if slot is not None:
            sw = slot_time_window(slot, default_dur)
            if sw is not None:
                return sw[0] < booking.end_minute and booking.start_minute < sw[1]
        if booking.slot_code and slot is not None:
            return normalize_key(booking.slot_code) == normalize_key(slot.code)
        return False
    if booking.slot_code and slot is not None:
        return normalize_key(booking.slot_code) == normalize_key(slot.code)
    return False


def validate_exams(
    data: ExamImportData, placements: tuple[ExamPlacement, ...]
) -> ValidationReport:
    """Independent validator for exam placements. Never reads solver variables."""
    violations: list[Violation] = []

    def add(kind: str, message: str) -> None:
        violations.append(Violation(kind, message))

    exams_by_code = {normalize_key(e.code): e for e in data.exams}
    all_days = effective_exam_days(data)
    normal_days = tuple(data.settings.exam_days)
    valid_normal_days = {normalize_key(d): idx for idx, d in enumerate(normal_days)}
    all_day_index = {normalize_key(d): idx for idx, d in enumerate(all_days)}
    valid_slots = {normalize_key(s.code): s for s in data.slots}
    default_dur = int(data.settings.exam_duration_minutes)
    use_eth = bool(data.settings.use_ethiopian_clock)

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

    room_usage: dict[tuple[str, str, str], list[tuple[str, int]]] = defaultdict(list)
    room_day_entries: dict[tuple[str, str], list[tuple[str, str, int]]] = defaultdict(list)
    section_day: dict[tuple[str, str], list[str]] = defaultdict(list)
    section_day_indices: dict[str, list[tuple[int, str, ExamItem]]] = defaultdict(list)
    invig_usage: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    invig_day_entries: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    common_slots: dict[str, list[tuple[str, str, str]]] = defaultdict(list)

    for p, exam in valid_rows:
        dk = normalize_key(p.day)
        sk = normalize_key(p.slot_code)
        rk = normalize_key(p.room_code)
        req_cap = effective_exam_capacity(exam, data)

        is_normal_day = dk in valid_normal_days or any(same_exam_day(p.day, d) for d in normal_days)
        is_approved_early = (
            not is_normal_day
            and bool(exam.fixed_day and exam.fixed_day.strip())
            and same_exam_day(p.day, exam.fixed_day)
            and is_early_exam_date(p.day, normal_days)
        )
        matched_all_idx = all_day_index.get(dk)
        if matched_all_idx is None:
            for idx_d, d_str in enumerate(all_days):
                if same_exam_day(p.day, d_str):
                    matched_all_idx = idx_d
                    break

        if not is_normal_day and not is_approved_early:
            add("day", f"Exam '{exam.code}' is on unknown exam day '{p.day}'.")
        else:
            ed = try_parse_ethiopian_date(p.day)
            if ed is not None and ethiopian_weekday(ed) == "Sunday":
                add(
                    "sunday_exam",
                    f"Exam '{exam.code}' is scheduled on Sunday '{p.day}'; "
                    "Sunday exams are not allowed (Saturday is allowed).",
                )

        slot_obj = valid_slots.get(sk)
        if slot_obj is None:
            add("slot", f"Exam '{exam.code}' uses unknown slot '{p.slot_code}'.")
        else:
            if exam.allowed_slot_codes:
                if not any(
                    slot_matches_spec(slot_obj, c, use_ethiopian_clock=use_eth)
                    for c in exam.allowed_slot_codes
                ):
                    add(
                        "allowed_slot",
                        f"Exam '{exam.code}' is placed in slot '{p.slot_code}', outside allowed shift(s) "
                        f"({', '.join(exam.allowed_slot_codes)}).",
                    )
            else:
                policy = resolve_exam_slot_policy(exam, data)
                if not policy["has_explicit_override"]:
                    if slot_is_exception_only(slot_obj):
                        t_disp = slot_display_clock(slot_obj, use_ethiopian_clock=use_eth)
                        add(
                            "exception_slot_unapproved",
                            f"Exam '{exam.code}' is placed in exception-only slot '{t_disp}' "
                            f"({slot_obj.code}) without explicit officer approval.",
                        )
                    elif policy.get("usual_slot_enforced"):
                        if not slot_matches_spec(
                            slot_obj, policy["usual_specs"][0], use_ethiopian_clock=use_eth
                        ):
                            t_disp = slot_display_clock(slot_obj, use_ethiopian_clock=use_eth)
                            add(
                                "year_usual_time",
                                f"Exam '{exam.code}' is placed at '{t_disp}', outside its year's "
                                f"usual time ({policy['usual_specs'][0]}) without officer override.",
                            )

        if exam.fixed_day and exam.fixed_day.strip():
            if not same_exam_day(p.day, exam.fixed_day):
                add(
                    "fixed_slot",
                    f"Exam '{exam.code}' is placed on day '{p.day}', "
                    f"but is pinned to day '{exam.fixed_day}'.",
                )

        if exam.fixed_slot_code and exam.fixed_slot_code.strip():
            if slot_obj is None or not slot_matches_spec(
                slot_obj, exam.fixed_slot_code, use_ethiopian_clock=use_eth
            ):
                add(
                    "fixed_slot",
                    f"Exam '{exam.code}' is placed in slot '{p.slot_code}', "
                    f"but is pinned to slot '{exam.fixed_slot_code}'.",
                )

        room = data.rooms.get(rk)
        if room is None:
            add("room", f"Exam '{exam.code}' uses unknown room '{p.room_code}'.")
        elif room.capacity < req_cap:
            add(
                "room_capacity",
                f"Exam '{exam.code}' uses room '{room.code}' (capacity {room.capacity}) "
                f"below required {req_cap}.",
            )

        room_usage[(rk, dk, sk)].append((exam.code, req_cap))
        room_day_entries[(rk, dk)].append((exam.code, sk, req_cap))

        for sec in exam.section_codes:
            sk_sec = normalize_key(sec)
            if sk_sec not in data.sections:
                add(
                    "unknown_section",
                    f"Exam '{exam.code}' references unknown section '{sec}'.",
                )
            section_day[(sk_sec, dk)].append(exam.code)
            if matched_all_idx is not None:
                section_day_indices[sk_sec].append((matched_all_idx, p.day, exam))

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
            invig_day_entries[(ik, dk)].append((exam.code, sk))

        if exam.common_group.strip():
            common_slots[normalize_key(exam.common_group)].append((exam.code, dk, sk))

    # Room clashes & room time overlaps (confirmed BDU rule: never share a room)
    for (rk, dk, sk), items in room_usage.items():
        if len(items) > 1:
            codes = [c for c, _cap in items]
            add(
                "room_clash",
                f"Room '{rk}' is double-booked on {dk} ({sk}): {', '.join(codes)}.",
            )

    for (rk, dk), entries in room_day_entries.items():
        if len(entries) < 2:
            continue
        for i in range(len(entries)):
            code_a, sk_a, _cap_a = entries[i]
            slot_a = valid_slots.get(sk_a)
            if slot_a is None:
                continue
            for j in range(i + 1, len(entries)):
                code_b, sk_b, _cap_b = entries[j]
                if sk_a == sk_b:
                    continue
                slot_b = valid_slots.get(sk_b)
                if slot_b is None:
                    continue
                if slots_overlap(slot_a, slot_b, default_dur):
                    add(
                        "room_time_overlap",
                        f"Room '{rk}' has overlapping exams on {dk}: "
                        f"{code_a} ({slot_a.label or slot_a.code}) and "
                        f"{code_b} ({slot_b.label or slot_b.code}).",
                    )

    for (sec_k, dk), codes in section_day.items():
        if len(codes) > 1:
            add(
                "section_daily_limit",
                f"Section '{sec_k}' has {len(codes)} exams on {dk} ({', '.join(codes)}); "
                "at most one exam per section per day is allowed.",
            )

    if data.settings.min_rest_days > 0 and data.settings.min_rest_days_hard:
        positions = exam_day_positions(all_days)
        for sec_k, entries in section_day_indices.items():
            ordered = sorted(entries, key=lambda item: positions[item[0]])
            for idx in range(len(ordered) - 1):
                d1, lbl1, ex1 = ordered[idx]
                d2, lbl2, ex2 = ordered[idx + 1]
                if d1 == d2:
                    continue
                if ex1.rest_day_exception or ex2.rest_day_exception:
                    continue
                rest = abs(positions[d2] - positions[d1]) - 1
                if rest < data.settings.min_rest_days:
                    add(
                        "min_rest_days",
                        f"Section '{sec_k}' has only {rest} rest day(s) between "
                        f"{ex1.code} ({lbl1}) and {ex2.code} ({lbl2}); minimum required is "
                        f"{data.settings.min_rest_days}.",
                    )

    for (ik, dk, sk), codes in invig_usage.items():
        if len(codes) > 1:
            add(
                "invigilator_clash",
                f"Invigilator '{ik}' is double-booked on {dk} ({sk}): {', '.join(codes)}.",
            )

    for (ik, dk), entries in invig_day_entries.items():
        if len(entries) < 2:
            continue
        for i in range(len(entries)):
            code_a, sk_a = entries[i]
            slot_a = valid_slots.get(sk_a)
            if slot_a is None:
                continue
            for j in range(i + 1, len(entries)):
                code_b, sk_b = entries[j]
                if sk_a == sk_b:
                    continue
                slot_b = valid_slots.get(sk_b)
                if slot_b is None:
                    continue
                if slots_overlap(slot_a, slot_b, default_dur):
                    add(
                        "invigilator_time_overlap",
                        f"Invigilator '{ik}' has overlapping exams on {dk}: "
                        f"{code_a} ({slot_a.label or slot_a.code}) and "
                        f"{code_b} ({slot_b.label or slot_b.code}).",
                    )

    for group_k, entries in common_slots.items():
        distinct = {(dk, sk) for _code, dk, sk in entries}
        if len(distinct) > 1:
            detail = ", ".join(f"{c}@{d}/{s}" for c, d, s in entries)
            add(
                "common_course_sync",
                f"Common exam group '{group_k}' does not share one date & time: {detail}.",
            )

    ext_bookings = getattr(data, "external_bookings", ())
    if ext_bookings:
        room_ext: dict[tuple[str, str], list[ExamExternalBooking]] = defaultdict(list)
        invig_ext: dict[tuple[str, str], list[ExamExternalBooking]] = defaultdict(list)
        for b in ext_bookings:
            key = (normalize_key(b.resource_key), _canonical_exam_day_key(b.day))
            if b.resource_kind == "room":
                room_ext[key].append(b)
            elif b.resource_kind == "invigilator":
                invig_ext[key].append(b)

        for p, exam in valid_rows:
            rk = normalize_key(p.room_code)
            sk = normalize_key(p.slot_code)
            slot_obj = valid_slots.get(sk)
            slot_lbl = (slot_obj.label or slot_obj.code) if slot_obj is not None else p.slot_code
            day_key = _canonical_exam_day_key(p.day)
            room_obj = data.rooms.get(rk)
            room_disp = room_obj.code if room_obj is not None else p.room_code
            for b in room_ext.get((rk, day_key), ()):
                if _booking_overlaps_slot(b, slot_obj, default_dur):
                    stype = "Class" if b.schedule_type == "class" else "Exam"
                    add(
                        "external_room_clash",
                        f"Room '{room_disp}' is booked by {b.holder_faculty} ({stype}) "
                        f"on {p.day} ({slot_lbl}).",
                    )
            for inv_name in exam.invigilators:
                ik = normalize_key(inv_name)
                inv_obj = data.invigilators.get(ik)
                inv_disp = inv_obj.name if inv_obj is not None else inv_name
                for b in invig_ext.get((ik, day_key), ()):
                    if _booking_overlaps_slot(b, slot_obj, default_dur):
                        stype = "Class" if b.schedule_type == "class" else "Exam"
                        add(
                            "external_invigilator_clash",
                            f"Invigilator '{inv_disp}' is booked by {b.holder_faculty} ({stype}) "
                            f"on {p.day} ({slot_lbl}).",
                        )

    return ValidationReport(tuple(violations))

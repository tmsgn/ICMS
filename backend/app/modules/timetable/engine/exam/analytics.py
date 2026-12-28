"""Pure exam schedule analytics: room stability moves + reasons, officer exceptions, time & gap summaries."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from ..ethiopian import ethiopian_to_jdn, try_parse_ethiopian_date
from ..keys import normalize_key
from .models import (
    ExamImportData,
    ExamItem,
    ExamPlacement,
    ExamSlot,
    earliest_normal_exam_day,
    effective_exam_capacity,
    effective_exam_days,
    exam_day_positions,
    exam_section_years,
    is_early_exam_date,
    slot_display_clock,
    slot_is_exception_only,
    slot_matches_spec,
    slots_overlap,
    usual_time_for_section,
)
from .validator import _booking_overlaps_slot, _canonical_exam_day_key


def analyze_exam_schedule(
    data: ExamImportData,
    placements: tuple[ExamPlacement, ...],
) -> dict[str, Any]:
    """Compute officer-facing summaries for an exam schedule version.

    Returns:
      - ``room_summary``: per-section room usage and exact reasons whenever a
        section moves out of its primary room.
      - ``exceptions``: explicit officer-approved rest-day exceptions and
        unusual-time / ``4:00`` exceptions to review before publishing.
      - ``time_summary``: exam counts per time slot overall and per section.
      - ``gap_summary``: per-section smallest calendar gap and free days.
    """
    exams_by_key = {normalize_key(e.code): e for e in data.exams}
    slots_by_key = {normalize_key(s.code): s for s in data.slots}
    all_days = effective_exam_days(data)
    day_index_by_key = {normalize_key(d): idx for idx, d in enumerate(all_days)}
    day_positions = exam_day_positions(all_days)
    default_dur = int(data.settings.exam_duration_minutes)
    use_eth = bool(data.settings.use_ethiopian_clock)

    valid_pairs: list[tuple[ExamPlacement, ExamItem]] = []
    for p in placements:
        ex = exams_by_key.get(normalize_key(p.exam_code))
        if ex is not None:
            valid_pairs.append((p, ex))

    # Index room usage by (room_key, day_key) to explain why a section's primary room was unavailable
    room_day_occupants: dict[tuple[str, str], list[tuple[ExamPlacement, ExamItem, ExamSlot | None]]] = (
        defaultdict(list)
    )
    for p, ex in valid_pairs:
        rk = normalize_key(p.room_code)
        dk = normalize_key(p.day)
        sl = slots_by_key.get(normalize_key(p.slot_code))
        room_day_occupants[(rk, dk)].append((p, ex, sl))

    ext_room_map: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for b in getattr(data, "external_bookings", ()):
        if b.resource_kind == "room":
            ext_room_map[(normalize_key(b.resource_key), _canonical_exam_day_key(b.day))].append(b)

    # Group placements per section
    by_section: dict[str, list[tuple[ExamPlacement, ExamItem]]] = defaultdict(list)
    for p, ex in valid_pairs:
        for sc in ex.section_codes:
            by_section[normalize_key(sc)].append((p, ex))

    # 1. Room stability & move explanations
    section_rooms_out: list[dict[str, Any]] = []
    sections_single_room = 0
    sections_moved = 0

    # 2. Officer exceptions
    rest_day_exceptions: list[dict[str, Any]] = []
    unusual_time_exceptions: list[dict[str, Any]] = []
    early_date_exceptions: list[dict[str, Any]] = []
    earliest_normal = earliest_normal_exam_day(tuple(data.settings.exam_days))

    # 3. Time distribution & 4. Gap summary
    overall_by_slot: Counter[str] = Counter()
    section_times_out: list[dict[str, Any]] = []
    section_gaps_out: list[dict[str, Any]] = []

    for sec_key in sorted(by_section):
        sec_obj = data.sections.get(sec_key)
        sec_code = sec_obj.code if sec_obj is not None else sec_key
        sec_display = sec_obj.display_name if sec_obj is not None else sec_code
        sec_year = int(sec_obj.year) if sec_obj is not None else 0
        sec_home = (sec_obj.home_room or "").strip() if sec_obj is not None else ""

        entries = by_section[sec_key]
        # Chronological sort by exam day then slot order
        def _entry_sort(item: tuple[ExamPlacement, ExamItem]) -> tuple[int, int, str]:
            p_it, ex_it = item
            d_idx = day_index_by_key.get(normalize_key(p_it.day), 999999)
            ed = try_parse_ethiopian_date(p_it.day)
            d_pos = ethiopian_to_jdn(ed) if ed is not None else d_idx
            sl_it = slots_by_key.get(normalize_key(p_it.slot_code))
            s_ord = sl_it.order if sl_it is not None else 999
            return (d_pos, s_ord, ex_it.code)

        entries_sorted = sorted(entries, key=_entry_sort)

        # Room counts
        room_counts: Counter[str] = Counter(p.room_code for p, _ex in entries_sorted)
        distinct_rooms = sorted(room_counts.keys(), key=lambda r: (-room_counts[r], r))
        # Pick primary room: most used, tie-break by class home_room, then alphabetically
        primary_room = min(
            distinct_rooms,
            key=lambda r: (
                -room_counts[r],
                0 if (sec_home and normalize_key(r) == normalize_key(sec_home)) else 1,
                r,
            ),
        )
        primary_room_obj = data.rooms.get(normalize_key(primary_room))

        moved_exams: list[dict[str, Any]] = []
        for p, ex in entries_sorted:
            if normalize_key(p.room_code) == normalize_key(primary_room):
                continue
            sl = slots_by_key.get(normalize_key(p.slot_code))
            req_cap = effective_exam_capacity(ex, data)
            reason_code = "room_reassigned"
            reason_text = f"Assigned to {p.room_code} instead of {primary_room}."

            if primary_room_obj is not None and primary_room_obj.capacity < req_cap:
                reason_code = "capacity"
                reason_text = (
                    f"{primary_room} holds {primary_room_obj.capacity} seats, below the "
                    f"{req_cap} seats required for {ex.course_code}"
                    + (f" ({len(ex.section_codes)} sections combined)" if len(ex.section_codes) > 1 else "")
                    + "."
                )
            else:
                # Check if primary room was occupied at the same or overlapping time
                pk = normalize_key(primary_room)
                dk = normalize_key(p.day)
                blockers: list[str] = []
                for op, oex, osl in room_day_occupants.get((pk, dk), ()):
                    if normalize_key(op.exam_code) == normalize_key(p.exam_code):
                        continue
                    same_slot = normalize_key(op.slot_code) == normalize_key(p.slot_code)
                    overlaps = (
                        sl is not None
                        and osl is not None
                        and slots_overlap(sl, osl, default_dur)
                    )
                    if same_slot or overlaps:
                        other_secs = ", ".join(oex.section_codes) or oex.course_code
                        other_time = (
                            slot_display_clock(osl, use_ethiopian_clock=use_eth)
                            if osl is not None
                            else op.slot_code
                        )
                        blockers.append(f"{other_secs} ({oex.course_code} at {other_time})")
                if blockers:
                    reason_code = "room_busy"
                    reason_text = (
                        f"{primary_room} is occupied on {p.day} by {', '.join(blockers[:2])}."
                    )
                else:
                    # Check external cross-faculty bookings on primary room
                    ext_holders = [
                        b.holder_faculty or "another faculty"
                        for b in ext_room_map.get((pk, _canonical_exam_day_key(p.day)), ())
                        if _booking_overlaps_slot(b, sl, default_dur)
                    ]
                    if ext_holders:
                        reason_code = "external_booking"
                        reason_text = (
                            f"{primary_room} is booked by {', '.join(sorted(set(ext_holders)))} on {p.day}."
                        )

            moved_exams.append(
                {
                    "exam_code": ex.code,
                    "course_code": ex.course_code,
                    "course_name": ex.course_name,
                    "day": p.day,
                    "slot_code": p.slot_code,
                    "slot_label": sl.label if sl is not None else p.slot_code,
                    "time": slot_display_clock(sl, use_ethiopian_clock=use_eth) if sl else p.slot_code,
                    "room_code": p.room_code,
                    "primary_room": primary_room,
                    "reason_code": reason_code,
                    "reason": reason_text,
                }
            )

        if len(distinct_rooms) <= 1:
            sections_single_room += 1
        else:
            sections_moved += 1

        section_rooms_out.append(
            {
                "section_code": sec_code,
                "section_display": sec_display,
                "year": sec_year,
                "primary_room": primary_room,
                "rooms": distinct_rooms,
                "room_count": len(distinct_rooms),
                "exam_count": len(entries_sorted),
                "moved_exams": moved_exams,
            }
        )

        # Time counts per section
        sec_time_counts: Counter[str] = Counter()
        for p, _ex in entries_sorted:
            sl = slots_by_key.get(normalize_key(p.slot_code))
            t_key = slot_display_clock(sl, use_ethiopian_clock=use_eth) if sl else p.slot_code
            sec_time_counts[t_key] += 1
        section_times_out.append(
            {
                "section_code": sec_code,
                "section_display": sec_display,
                "year": sec_year,
                "exam_count": len(entries_sorted),
                "by_time": dict(sorted(sec_time_counts.items())),
            }
        )

        # Gap summary & rest-day exceptions per section
        day_pos_entries: list[tuple[int, ExamPlacement, ExamItem]] = []
        for p, ex in entries_sorted:
            ed = try_parse_ethiopian_date(p.day)
            if ed is not None:
                pos = ethiopian_to_jdn(ed)
            else:
                d_idx = day_index_by_key.get(normalize_key(p.day))
                pos = day_positions[d_idx] if (d_idx is not None and d_idx < len(day_positions)) else 0
            day_pos_entries.append((pos, p, ex))
        day_pos_entries.sort(key=lambda item: (item[0], item[2].code))

        min_gap_days: int | None = None
        min_free_days: int | None = None
        min_rest_req = max(0, int(data.settings.min_rest_days))

        for idx in range(len(day_pos_entries) - 1):
            pos1, p1, ex1 = day_pos_entries[idx]
            pos2, p2, ex2 = day_pos_entries[idx + 1]
            gap = abs(pos2 - pos1)
            free_days = max(0, gap - 1) if gap > 0 else 0
            if min_gap_days is None or gap < min_gap_days:
                min_gap_days = gap
            if min_free_days is None or free_days < min_free_days:
                min_free_days = free_days

            if min_rest_req > 0 and data.settings.min_rest_days_hard and free_days < min_rest_req:
                if ex1.rest_day_exception or ex2.rest_day_exception:
                    reasons = [
                        r.strip()
                        for r in (ex1.rest_day_exception_reason, ex2.rest_day_exception_reason)
                        if r and r.strip()
                    ]
                    rest_day_exceptions.append(
                        {
                            "section_code": sec_code,
                            "section_display": sec_display,
                            "year": sec_year,
                            "first_exam_code": ex1.code,
                            "first_course": f"{ex1.course_code} — {ex1.course_name}",
                            "first_day": p1.day,
                            "second_exam_code": ex2.code,
                            "second_course": f"{ex2.course_code} — {ex2.course_name}",
                            "second_day": p2.day,
                            "free_days": free_days,
                            "required_free_days": min_rest_req,
                            "reason": "; ".join(reasons) or "Approved by timetable officer",
                        }
                    )

        section_gaps_out.append(
            {
                "section_code": sec_code,
                "section_display": sec_display,
                "year": sec_year,
                "exam_count": len(day_pos_entries),
                "min_gap_days": min_gap_days,
                "min_free_days": min_free_days,
                "dates": [p.day for _pos, p, _ex in day_pos_entries],
            }
        )

    # Unusual-time / exception-slot and early-date summary (per exam placement, deduplicated)
    for p, ex in valid_pairs:
        sl = slots_by_key.get(normalize_key(p.slot_code))
        t_key = slot_display_clock(sl, use_ethiopian_clock=use_eth) if sl else p.slot_code
        overall_by_slot[t_key] += 1

        if is_early_exam_date(p.day, tuple(data.settings.exam_days)):
            ed_early = try_parse_ethiopian_date(p.day)
            days_early = (
                (earliest_normal[1] - ethiopian_to_jdn(ed_early))
                if (earliest_normal is not None and ed_early is not None)
                else 0
            )
            period_start_label = earliest_normal[0] if earliest_normal is not None else ""
            early_date_exceptions.append(
                {
                    "exam_code": ex.code,
                    "course_code": ex.course_code,
                    "course_name": ex.course_name,
                    "section_codes": list(ex.section_codes),
                    "common_group": ex.common_group,
                    "day": p.day,
                    "slot_code": p.slot_code,
                    "time": t_key,
                    "period_start": period_start_label,
                    "days_early": days_early,
                    "reason": (
                        f"Early exam scheduled {days_early} day(s) before the exam period "
                        f"(starts {period_start_label})."
                        if period_start_label
                        else "Early exam scheduled before the normal exam period."
                    ),
                }
            )

        if sl is None:
            continue
        years = exam_section_years(ex, data)
        usual_specs: list[str] = []
        for sc in ex.section_codes:
            sec_obj = data.sections.get(normalize_key(sc))
            u = usual_time_for_section(
                sec_obj,
                data.settings.year_usual_slots,
                data.settings.program_year_usual_slots,
            )
            if u and u not in usual_specs:
                usual_specs.append(u)

        is_exc_slot = slot_is_exception_only(sl)
        outside_usual = bool(
            usual_specs
            and not all(slot_matches_spec(sl, u, use_ethiopian_clock=use_eth) for u in usual_specs)
        )
        if is_exc_slot or outside_usual:
            if is_exc_slot:
                reason = f"Placed in exception-only slot {t_key}"
            elif len(usual_specs) > 1 and len(years) > 1:
                reason = (
                    f"Cross-year common exam (years {', '.join(str(y) for y in years)}) "
                    f"assigned to {t_key}"
                )
            elif len(usual_specs) > 1:
                reason = (
                    f"Common exam across programs with different usual times "
                    f"({', '.join(usual_specs)}) assigned to {t_key}"
                )
            else:
                sec_labels = ", ".join(ex.section_codes)
                if len(years) == 1:
                    reason = (
                        f"Usual time for {sec_labels} (Year {years[0]}) is {usual_specs[0]}, "
                        f"placed at {t_key}"
                    )
                else:
                    reason = f"Usual time is {usual_specs[0]}, placed at {t_key}"
            unusual_time_exceptions.append(
                {
                    "exam_code": ex.code,
                    "course_code": ex.course_code,
                    "course_name": ex.course_name,
                    "section_codes": list(ex.section_codes),
                    "years": years,
                    "common_group": ex.common_group,
                    "day": p.day,
                    "slot_code": p.slot_code,
                    "time": t_key,
                    "usual_times": usual_specs,
                    "is_exception_slot": is_exc_slot,
                    "reason": reason,
                }
            )

    return {
        "room_summary": {
            "sections_total": len(section_rooms_out),
            "sections_single_room": sections_single_room,
            "sections_moved": sections_moved,
            "section_rooms": section_rooms_out,
        },
        "exceptions": {
            "rest_day_exceptions": rest_day_exceptions,
            "unusual_time_exceptions": unusual_time_exceptions,
            "early_date_exceptions": early_date_exceptions,
            "total_count": (
                len(rest_day_exceptions)
                + len(unusual_time_exceptions)
                + len(early_date_exceptions)
            ),
        },
        "time_summary": {
            "overall_by_time": dict(sorted(overall_by_slot.items())),
            "by_section": section_times_out,
        },
        "gap_summary": {
            "min_free_days_overall": min(
                (g["min_free_days"] for g in section_gaps_out if g["min_free_days"] is not None),
                default=None,
            ),
            "by_section": section_gaps_out,
        },
    }

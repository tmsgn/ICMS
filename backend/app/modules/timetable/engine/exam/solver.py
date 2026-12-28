"""CP-SAT exam schedule solver for BDU faculties.

Uses a two-stage Hall-certified CP-SAT decomposition with an automatic joint
time+room CP-SAT fallback:
  - Stage A (Time & shift assignment): assigns (day, slot) per exam subject to
    1 exam/section/day, common-course sync, per-year usual time and exception-only
    slot rules (4:00 only when explicitly chosen by the officer), invigilator
    clashes and maximal overlapping slot cliques, calendar-aware rest days
    (hard >= 1 free day for finals unless officer-approved exception), and exact
    Hall room-capacity tier bounds per (day, maximal overlapping slot clique).
  - Stage B (Room assignment): given the Stage A time schedule, assigns rooms
    subject to capacity, room clash/overlap exclusion, and strong per-section
    room stability (``w_exam_room_stability``: keep one room per section when
    capacity allows).
  - Joint fallback: whenever Stage B fails after Stage A succeeds (and the run
    was not cancelled), the solver runs ``solve_exams_joint`` over the full
    (day, slot, room) model within the remaining time limit. ``INFEASIBLE`` is
    returned only if the joint model (or Stage A's necessary constraints) proves
    it, accompanied by actionable diagnostics naming affected sections and what
    the officer can change. Rules are NEVER silently relaxed.

Confirmed BDU hard rules:
  - Saturday exams allowed; Sunday exams NEVER allowed.
  - At most ONE exam per section per day.
  - Common courses (sharing a ``common_group``) MUST share the exact same
    exam day and time slot across all sections.
  - Two exams NEVER share a room at the same or overlapping time.
  - Room capacity >= required capacity (explicit ``min_capacity`` or derived
    from section enrollment x ``seating_ratio``).
  - Usual time per year (default 2nd year 8:00, 3rd+ 2:30; editable per faculty
    and term). ``4:00`` (exception-only slots) ONLY when explicitly assigned by
    the officer. Cross-year common exams with conflicting usual times require
    the officer to pick a time.
  - Finals: every section has at least one free day between exams (hard
    ``min_rest_days = 1``), unless the officer explicitly approves an exception.
  - No invigilator double-booking or time-interval overlap; respects available days.
Soft goals:
  - Room stability per section (``w_exam_room_stability``: one room across all exams).
  - Soft rest-day spacing when ``min_rest_days_hard=False`` (mid exams).
"""

from __future__ import annotations

from collections import defaultdict
import os
import threading
from time import monotonic

from ortools.sat.python import cp_model

from ..ethiopian import ethiopian_weekday, try_parse_ethiopian_date
from ..keys import normalize_key
from ..seeding import draw_seed
from .models import (
    ExamExternalBooking,
    ExamImportData,
    ExamPlacement,
    ExamRoom,
    ExamSlot,
    ExamSolveResult,
    effective_exam_capacity,
    effective_exam_days,
    exam_day_positions,
    find_cross_year_common_groups,
    is_early_exam_date,
    max_spaced_exams_in_days,
    resolve_exam_slot_policy,
    same_exam_day,
    slot_display_clock,
    slot_time_window,
)
from .validator import _booking_overlaps_slot, _canonical_exam_day_key

_TIMEOUT_MSG = (
    "Exam solver reached its time limit before finding a valid schedule. "
    "Try increasing the time limit or adding exam days/rooms."
)
_INFEASIBLE_MSG = (
    "No valid exam schedule could satisfy all hard constraints without relaxing rules."
)


def _worker_count() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def _solve_exam_with_cancel(
    solver: cp_model.CpSolver,
    model: cp_model.CpModel,
    cancel_event: threading.Event | None,
) -> int:
    """Run CP-SAT exam solve while a watchdog calls StopSearch() on cancellation."""
    if cancel_event is None:
        return solver.Solve(model)
    if cancel_event.is_set():
        return cp_model.UNKNOWN

    done = threading.Event()

    def watch() -> None:
        while not done.wait(0.05):
            if cancel_event.is_set():
                solver.StopSearch()
                return

    watcher = threading.Thread(target=watch, name="cp-sat-exam-cancel", daemon=True)
    watcher.start()
    try:
        return solver.Solve(model)
    finally:
        done.set()
        watcher.join(timeout=1.0)


def _index_exam_external_bookings(
    data: ExamImportData,
) -> tuple[
    dict[tuple[str, str], list[ExamExternalBooking]],
    dict[tuple[str, str], list[ExamExternalBooking]],
]:
    room_ext: dict[tuple[str, str], list[ExamExternalBooking]] = defaultdict(list)
    invig_ext: dict[tuple[str, str], list[ExamExternalBooking]] = defaultdict(list)
    for b in getattr(data, "external_bookings", ()):
        key = (normalize_key(b.resource_key), _canonical_exam_day_key(b.day))
        if b.resource_kind == "room":
            room_ext[key].append(b)
        elif b.resource_kind == "invigilator":
            invig_ext[key].append(b)
    return room_ext, invig_ext


def _ext_block_holders(
    ext_map: dict[tuple[str, str], list[ExamExternalBooking]],
    resource_key: str,
    day_label: str,
    slot: ExamSlot,
    default_dur: int,
) -> list[str]:
    if not ext_map:
        return []
    key = (normalize_key(resource_key), _canonical_exam_day_key(day_label))
    holders: list[str] = []
    for b in ext_map.get(key, ()):
        if _booking_overlaps_slot(b, slot, default_dur) and b.holder_faculty:
            holders.append(b.holder_faculty)
    return holders


def _is_ext_blocked(
    ext_map: dict[tuple[str, str], list[ExamExternalBooking]],
    resource_key: str,
    day_label: str,
    slot: ExamSlot,
    default_dur: int,
) -> bool:
    if not ext_map:
        return False
    key = (normalize_key(resource_key), _canonical_exam_day_key(day_label))
    for b in ext_map.get(key, ()):
        if _booking_overlaps_slot(b, slot, default_dur):
            return True
    return False


def _overlapping_cliques(slots: tuple[ExamSlot, ...], default_dur: int) -> list[tuple[int, ...]]:
    """Return exact maximal cliques of the slot overlap interval graph."""
    windows: list[tuple[int, int, int]] = []
    untimed: list[tuple[int, ...]] = []
    for idx, slot in enumerate(slots):
        w = slot_time_window(slot, default_dur)
        if w is not None:
            windows.append((idx, w[0], w[1]))
        else:
            untimed.append((idx,))

    raw_sets: list[frozenset[int]] = []
    for _i, start_i, _end_i in windows:
        active = frozenset(j for j, sj, ej in windows if sj <= start_i < ej)
        if active:
            raw_sets.append(active)

    unique = sorted(set(raw_sets), key=lambda s: (-len(s), sorted(s)))
    maximal: list[frozenset[int]] = []
    for cand in unique:
        if not any(cand < existing for existing in maximal):
            maximal.append(cand)

    result = [tuple(sorted(s)) for s in maximal]
    result.extend(untimed)
    result.sort()
    return result


def _validate_exam_domains(
    data: ExamImportData,
    days: tuple[str, ...],
    slots: tuple[ExamSlot, ...],
    rooms: list[ExamRoom],
) -> tuple[list[list[int]], list[list[int]], list[int], list[list[ExamRoom]], list[str]]:
    """Compute per-exam legal days, slots, required capacity, fitting rooms, and diagnostics."""
    exam_days_allowed: list[list[int]] = []
    exam_slots_allowed: list[list[int]] = []
    exam_req_caps: list[int] = []
    exam_fitting_rooms: list[list[ExamRoom]] = []
    diagnostics: list[str] = []

    # 0. Sunday exam days are never allowed (Saturdays are allowed)
    for d_str in days:
        ed = try_parse_ethiopian_date(d_str)
        if ed is not None and ethiopian_weekday(ed) == "Sunday":
            diagnostics.append(
                f"Exam day '{d_str}' falls on a Sunday; Sunday exams are not allowed "
                "(Saturday is allowed). Remove Sunday dates from Exam Days."
            )

    # 1. Unresolved common exams with conflicting usual times must be decided by the officer first
    for group in find_cross_year_common_groups(data):
        if group["needs_officer_choice"]:
            all_secs = [
                sc
                for yr in group["years"]
                for sc in group["sections_by_year"].get(str(yr), ())
            ]
            titles = ", ".join(group["course_names"][:2]) or group["common_group"]
            if len(group["years"]) > 1:
                yrs_desc = ", ".join(
                    f"Year {yr} (usual {group['usual_times_by_year'].get(str(yr)) or 'any'})"
                    for yr in group["years"]
                )
                diagnostics.append(
                    f"Common exam '{titles}' ({group['common_group']}) spans multiple years with "
                    f"different usual times ({yrs_desc}) for sections {', '.join(all_secs)}. "
                    "Choose a single time (for example 4:00, 2:30, or 8:00) for this common exam."
                )
            else:
                sec_times = group.get("usual_times_by_section") or {}
                secs_desc = ", ".join(
                    f"{sc} (usual {sec_times.get(sc) or 'any'})" for sc in sorted(sec_times)
                ) or ", ".join(all_secs)
                diagnostics.append(
                    f"Common exam '{titles}' ({group['common_group']}) combines sections with "
                    f"different usual times ({secs_desc}). "
                    "Choose a single time (for example 4:00, 2:30, or 8:00) for this common exam."
                )

    normal_day_keys = {normalize_key(d) for d in data.settings.exam_days}
    normal_day_indices = [
        d_idx for d_idx, d in enumerate(days) if normalize_key(d) in normal_day_keys
    ]

    for exam in data.exams:
        exam_diag_added = False
        if exam.fixed_day and exam.fixed_day.strip():
            # Start with full day universe (including early pinned exception dates)
            allowed_day_indices = list(range(len(days)))
        else:
            # Unpinned exams may ONLY be placed inside the normal exam period
            allowed_day_indices = list(normal_day_indices)

        for inv_name in exam.invigilators:
            inv = data.invigilators.get(normalize_key(inv_name))
            if inv is not None and inv.available_days:
                allowed_day_indices = [
                    d_idx
                    for d_idx in allowed_day_indices
                    if any(same_exam_day(days[d_idx], inv_d) for inv_d in inv.available_days)
                ]

        if exam.fixed_day and exam.fixed_day.strip():
            fday_clean = exam.fixed_day.strip()
            ed_pin = try_parse_ethiopian_date(fday_clean)
            if ed_pin is not None and ethiopian_weekday(ed_pin) == "Sunday":
                diagnostics.append(
                    f"Exam '{exam.code}' ({exam.course_name}) is pinned to Sunday '{fday_clean}'. "
                    "Sunday exams are not allowed (Saturday is allowed)."
                )
                allowed_day_indices = []
                exam_diag_added = True
            else:
                matching_days = [
                    d_idx for d_idx, d in enumerate(days) if same_exam_day(d, fday_clean)
                ]
                if not matching_days:
                    diagnostics.append(
                        f"Exam '{exam.code}' ({exam.course_name}) is pinned to day '{fday_clean}', "
                        "which is neither in exam_days nor a valid non-Sunday date before the exam period."
                    )
                    allowed_day_indices = []
                    exam_diag_added = True
                else:
                    intersected_days = [d_idx for d_idx in allowed_day_indices if d_idx in matching_days]
                    if not intersected_days:
                        diagnostics.append(
                            f"Exam '{exam.code}' ({exam.course_name}) is pinned to day '{fday_clean}', "
                            "which conflicts with its invigilator availability."
                        )
                        exam_diag_added = True
                    allowed_day_indices = intersected_days

        policy = resolve_exam_slot_policy(exam, data)
        allowed_slot_indices = list(policy["legal_slot_indices"])

        if policy["has_year_conflict"]:
            secs_txt = ", ".join(exam.section_codes)
            if len(policy["years"]) > 1:
                diagnostics.append(
                    f"Exam '{exam.code}' ({exam.course_name}, sections {secs_txt}) spans multiple "
                    f"years with different usual times ({', '.join(policy['usual_specs'])}). "
                    "Choose a specific time slot for this exam."
                )
            else:
                diagnostics.append(
                    f"Exam '{exam.code}' ({exam.course_name}, sections {secs_txt}) spans sections "
                    f"with different usual times ({', '.join(policy['usual_specs'])}). "
                    "Choose a specific time slot for this exam."
                )
            exam_diag_added = True
        elif policy["missing_usual_slot"]:
            secs_txt = ", ".join(exam.section_codes)
            diagnostics.append(
                f"Exam '{exam.code}' ({exam.course_name}, sections {secs_txt}) requires usual time "
                f"{policy['usual_specs'][0]}, but no matching exam slot is configured. "
                "Add that time slot in Days, Slots & Halls or update the usual time per year."
            )
            exam_diag_added = True
        elif exam.fixed_slot_code and exam.fixed_slot_code.strip() and not allowed_slot_indices:
            diagnostics.append(
                f"Exam '{exam.code}' ({exam.course_name}) is pinned to slot '{exam.fixed_slot_code}', "
                "which is not in exam slots or conflicts with its allowed_slot_codes."
            )
            exam_diag_added = True

        req_cap = effective_exam_capacity(exam, data)
        fitting_rooms = [r for r in rooms if r.capacity >= req_cap]
        if not exam_diag_added and (not allowed_day_indices or not allowed_slot_indices or not fitting_rooms):
            secs_txt = ", ".join(exam.section_codes) or exam.code
            if not fitting_rooms:
                max_cap = max((r.capacity for r in rooms), default=0)
                diagnostics.append(
                    f"Section(s) {secs_txt} — exam '{exam.code}' ({exam.course_code} {exam.course_name}) "
                    f"needs {req_cap} seats, but the largest available hall holds {max_cap}. "
                    "Add a larger exam hall or adjust seating ratio / room capacities."
                )
            else:
                diagnostics.append(
                    f"Exam '{exam.code}' ({exam.course_name}, sections {secs_txt}) has no legal "
                    f"(day, slot, room) choice (required capacity {req_cap}). Check exam days, "
                    "configured slots, allowed shifts, and invigilator availability."
                )

        exam_days_allowed.append(allowed_day_indices)
        exam_slots_allowed.append(allowed_slot_indices)
        exam_req_caps.append(req_cap)
        exam_fitting_rooms.append(fitting_rooms)

    return exam_days_allowed, exam_slots_allowed, exam_req_caps, exam_fitting_rooms, diagnostics


def _add_spacing_terms(
    model: cp_model.CpModel,
    data: ExamImportData,
    days: tuple[str, ...],
    sec_day_strict_vars: dict[tuple[str, int], list[cp_model.IntVar]],
    sec_day_all_vars: dict[tuple[str, int], list[cp_model.IntVar]],
) -> list[object]:
    """Add hard min_rest_days constraints (honoring officer rest_day_exception) and soft spacing terms."""
    day_positions = exam_day_positions(days)
    min_rest = max(0, int(data.settings.min_rest_days))
    all_sec_keys = sorted(
        {normalize_key(s.code) for s in data.sections.values()}
        | {sk for sk, _d in sec_day_all_vars}
    )
    time_terms: list[object] = []

    for sec_k in all_sec_keys:
        if min_rest > 0 and data.settings.min_rest_days_hard:
            # Hard rule applies to all exams NOT explicitly marked rest_day_exception by the officer.
            strict_flags: dict[int, cp_model.IntVar] = {}
            for d_idx in range(len(days)):
                bucket = sec_day_strict_vars.get((sec_k, d_idx))
                if bucket:
                    if len(bucket) == 1:
                        strict_flags[d_idx] = bucket[0]
                    else:
                        flag = model.NewBoolVar(f"secday_strict_{sec_k}_{d_idx}")
                        model.Add(flag == sum(bucket))
                        strict_flags[d_idx] = flag
            sorted_d = sorted(strict_flags)
            for a_pos in range(len(sorted_d)):
                d1 = sorted_d[a_pos]
                for b_pos in range(a_pos + 1, len(sorted_d)):
                    d2 = sorted_d[b_pos]
                    gap = abs(day_positions[d2] - day_positions[d1])
                    if gap == 0:
                        continue
                    rest = max(0, gap - 1)
                    if rest < min_rest:
                        model.Add(strict_flags[d1] + strict_flags[d2] <= 1)

            # Still softly prefer keeping rest days for officer-exempt exams when possible.
            all_flags: dict[int, cp_model.IntVar] = {}
            for d_idx in range(len(days)):
                bucket = sec_day_all_vars.get((sec_k, d_idx))
                if bucket:
                    if len(bucket) == 1:
                        all_flags[d_idx] = bucket[0]
                    else:
                        flag = model.NewBoolVar(f"secday_all_{sec_k}_{d_idx}")
                        model.Add(flag == sum(bucket))
                        all_flags[d_idx] = flag
            sorted_all = sorted(all_flags)
            for a_pos in range(len(sorted_all)):
                d1 = sorted_all[a_pos]
                for b_pos in range(a_pos + 1, len(sorted_all)):
                    d2 = sorted_all[b_pos]
                    gap = abs(day_positions[d2] - day_positions[d1])
                    if gap == 0:
                        continue
                    rest = max(0, gap - 1)
                    if rest < min_rest and not (d1 in strict_flags and d2 in strict_flags):
                        both = model.NewBoolVar(f"rest_exc_{sec_k}_{d1}_{d2}")
                        model.Add(both >= all_flags[d1] + all_flags[d2] - 1)
                        time_terms.append(25 * (min_rest - rest) * both)
        else:
            # Soft spacing (mid exams or non-hard min_rest_days)
            day_flags: dict[int, cp_model.IntVar] = {}
            for d_idx in range(len(days)):
                bucket = sec_day_all_vars.get((sec_k, d_idx))
                if bucket:
                    if len(bucket) == 1:
                        day_flags[d_idx] = bucket[0]
                    else:
                        flag = model.NewBoolVar(f"secday_{sec_k}_{d_idx}")
                        model.Add(flag == sum(bucket))
                        day_flags[d_idx] = flag
            sorted_d = sorted(day_flags)
            for a_pos in range(len(sorted_d)):
                d1 = sorted_d[a_pos]
                for b_pos in range(a_pos + 1, len(sorted_d)):
                    d2 = sorted_d[b_pos]
                    gap = abs(day_positions[d2] - day_positions[d1])
                    if gap == 0:
                        continue
                    rest = max(0, gap - 1)
                    if min_rest > 0 and rest < min_rest:
                        both = model.NewBoolVar(f"rest_{sec_k}_{d1}_{d2}")
                        model.Add(both >= day_flags[d1] + day_flags[d2] - 1)
                        time_terms.append(25 * (min_rest - rest) * both)
                    elif min_rest == 0 and gap == 1:
                        both = model.NewBoolVar(f"consec_{sec_k}_{d1}_{d2}")
                        model.Add(both >= day_flags[d1] + day_flags[d2] - 1)
                        time_terms.append(25 * both)
    return time_terms


def _sort_placements(
    placements: list[ExamPlacement], days: tuple[str, ...], slots: tuple[ExamSlot, ...]
) -> tuple[ExamPlacement, ...]:
    day_order = {d: i for i, d in enumerate(days)}
    slot_order = {s.code: (s.order, s.code) for s in slots}
    placements.sort(
        key=lambda p: (
            day_order.get(p.day, 0),
            slot_order.get(p.slot_code, (0, p.slot_code)),
            p.exam_code,
        )
    )
    return tuple(placements)


# Fallback label when an external booking has no holder faculty name recorded.
_UNKNOWN_HOLDER = "another faculty"


def _exam_external_blocker_diagnostics(data: ExamImportData) -> tuple[str, ...]:
    """Summarize shared halls and invigilators blocked by other faculties on global INFEASIBLE."""
    ext_bookings = getattr(data, "external_bookings", ())
    if not ext_bookings:
        return ()

    default_dur = int(getattr(data.settings, "exam_duration_minutes", 90) or 90)
    exam_days = effective_exam_days(data)
    slots = tuple(data.slots)
    if not exam_days or not slots:
        return ()

    room_ext, invig_ext = _index_exam_external_bookings(data)
    notes: list[str] = []

    total_per_room = len(exam_days) * len(slots)
    room_notes: list[tuple[int, str]] = []
    for r_key, room in data.rooms.items():
        blocked = 0
        holders: dict[str, int] = defaultdict(int)
        for d in exam_days:
            dk = _canonical_exam_day_key(d)
            bookings = room_ext.get((r_key, dk), ())
            if not bookings:
                continue
            for sl in slots:
                holders_here = {
                    (b.holder_faculty or _UNKNOWN_HOLDER)
                    for b in bookings
                    if _booking_overlaps_slot(b, sl, default_dur)
                }
                if holders_here:
                    blocked += 1
                    for h in holders_here:
                        holders[h] += 1
        if blocked > 0:
            free = max(0, total_per_room - blocked)
            holder_txt = ", ".join(
                f"{h} ({cnt} slots)"
                for h, cnt in sorted(holders.items(), key=lambda kv: (-kv[1], kv[0]))
            )
            room_notes.append(
                (
                    blocked,
                    f"Hall '{room.code}' has {free} of {total_per_room} exam slot(s) free "
                    f"({blocked} booked externally). Blocked by: {holder_txt}.",
                )
            )
    for _cnt, line in sorted(room_notes, key=lambda kv: (-kv[0], kv[1]))[:5]:
        notes.append(line)

    needed_invigs: dict[str, int] = defaultdict(int)
    for exam in data.exams:
        for inv_name in exam.invigilators:
            needed_invigs[normalize_key(inv_name)] += 1

    invig_notes: list[tuple[int, str]] = []
    for i_key, req_cnt in needed_invigs.items():
        inv = data.invigilators.get(i_key)
        if inv is None:
            continue
        allowed_day_keys = (
            {_canonical_exam_day_key(d) for d in inv.available_days}
            if inv.available_days
            else {_canonical_exam_day_key(d) for d in exam_days}
        )
        avail = 0
        blocked = 0
        holders: dict[str, int] = defaultdict(int)
        for d in exam_days:
            dk = _canonical_exam_day_key(d)
            if dk not in allowed_day_keys:
                continue
            bookings = invig_ext.get((i_key, dk), ())
            for sl in slots:
                avail += 1
                if not bookings:
                    continue
                holders_here = {
                    (b.holder_faculty or _UNKNOWN_HOLDER)
                    for b in bookings
                    if _booking_overlaps_slot(b, sl, default_dur)
                }
                if holders_here:
                    blocked += 1
                    for h in holders_here:
                        holders[h] += 1
        if blocked > 0:
            free = max(0, avail - blocked)
            holder_txt = ", ".join(
                f"{h} ({cnt} slots)"
                for h, cnt in sorted(holders.items(), key=lambda kv: (-kv[1], kv[0]))
            )
            invig_notes.append(
                (
                    blocked,
                    f"Invigilator '{inv.name}' needs {req_cnt} exam slot(s); "
                    f"{free} of {avail} available slot(s) remain free "
                    f"({blocked} booked externally). Blocked by: {holder_txt}.",
                )
            )
    for _cnt, line in sorted(invig_notes, key=lambda kv: (-kv[0], kv[1]))[:5]:
        notes.append(line)

    return tuple(notes)


def _diagnose_with_cpsat_assumptions(
    data: ExamImportData,
    days: tuple[str, ...],
    slots: tuple[ExamSlot, ...],
    rooms: list[ExamRoom],
    allowed_days_all: list[list[int]],
    allowed_slots_all: list[list[int]],
    exam_req_caps: list[int],
) -> list[str]:
    """Run a fast assumption-based CP-SAT diagnostic to isolate conflicting sections/rules."""
    default_dur = int(data.settings.exam_duration_minutes)
    cliques = _overlapping_cliques(slots, default_dur)
    day_positions = exam_day_positions(days)
    min_rest = max(0, int(data.settings.min_rest_days))

    model = cp_model.CpModel()
    assumptions: list[cp_model.IntVar] = []
    label_by_lit: dict[int, tuple[str, str]] = {}

    sec_assump: dict[str, cp_model.IntVar] = {}
    for sec in sorted(data.sections.values(), key=lambda s: s.code):
        sk = normalize_key(sec.code)
        av = model.NewBoolVar(f"a_sec_{sk}")
        sec_assump[sk] = av
        assumptions.append(av)
        label_by_lit[av.Index()] = ("section", sec.code)

    rest_assump: dict[str, cp_model.IntVar] = {}
    if min_rest > 0 and data.settings.min_rest_days_hard:
        for sec in sorted(data.sections.values(), key=lambda s: s.code):
            sk = normalize_key(sec.code)
            av = model.NewBoolVar(f"a_rest_{sk}")
            rest_assump[sk] = av
            assumptions.append(av)
            label_by_lit[av.Index()] = ("rest", sec.code)

    room_tier_assump = model.NewBoolVar("a_room_tiers")
    assumptions.append(room_tier_assump)
    label_by_lit[room_tier_assump.Index()] = ("rooms", "hall capacity limits")

    common_assump = model.NewBoolVar("a_common_sync")
    assumptions.append(common_assump)
    label_by_lit[common_assump.Index()] = ("common", "common-course sync")

    time_vars: list[dict[tuple[int, int], cp_model.IntVar]] = []
    sec_day_all: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    sec_day_strict: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)

    for e_idx, exam in enumerate(data.exams):
        t_map: dict[tuple[int, int], cp_model.IntVar] = {}
        for d_idx in allowed_days_all[e_idx]:
            for s_idx in allowed_slots_all[e_idx]:
                tv = model.NewBoolVar(f"dt_{e_idx}_{d_idx}_{s_idx}")
                t_map[(d_idx, s_idx)] = tv
                for sc in exam.section_codes:
                    sk = normalize_key(sc)
                    sec_day_all[(sk, d_idx)].append(tv)
                    if not exam.rest_day_exception:
                        sec_day_strict[(sk, d_idx)].append(tv)
        if not t_map:
            return []
        sec_lits = [sec_assump[normalize_key(sc)] for sc in exam.section_codes if normalize_key(sc) in sec_assump]
        if sec_lits:
            model.Add(sum(t_map.values()) == 1).OnlyEnforceIf(sec_lits)
            model.Add(sum(t_map.values()) <= 1)
        else:
            model.AddExactlyOne(list(t_map.values()))
        time_vars.append(t_map)

    for (sk, _d), bucket in sec_day_all.items():
        if len(bucket) > 1:
            model.Add(sum(bucket) <= 1)

    if min_rest > 0 and data.settings.min_rest_days_hard:
        for sk, av in rest_assump.items():
            for d1 in range(len(days)):
                b1 = sec_day_strict.get((sk, d1))
                if not b1:
                    continue
                for d2 in range(d1 + 1, len(days)):
                    b2 = sec_day_strict.get((sk, d2))
                    if not b2:
                        continue
                    gap = abs(day_positions[d2] - day_positions[d1])
                    if gap > 0 and (gap - 1) < min_rest:
                        model.Add(sum(b1) + sum(b2) <= 1).OnlyEnforceIf(av)

    cap_thresholds = sorted(set(exam_req_caps))
    for d_idx in range(len(days)):
        for clique in cliques:
            for thresh in cap_thresholds:
                avail_rooms = sum(1 for r in rooms if r.capacity >= thresh)
                demanding = [
                    time_vars[e_idx][(d_idx, s_idx)]
                    for e_idx in range(len(data.exams))
                    if exam_req_caps[e_idx] >= thresh
                    for s_idx in clique
                    if (d_idx, s_idx) in time_vars[e_idx]
                ]
                if len(demanding) > avail_rooms:
                    model.Add(sum(demanding) <= avail_rooms).OnlyEnforceIf(room_tier_assump)

    common_groups: dict[str, list[int]] = defaultdict(list)
    for e_idx, exam in enumerate(data.exams):
        if exam.common_group.strip():
            common_groups[normalize_key(exam.common_group)].append(e_idx)
    for members in common_groups.values():
        if len(members) < 2:
            continue
        anchor = members[0]
        for other in members[1:]:
            for ds in set(time_vars[anchor].keys()) | set(time_vars[other].keys()):
                a_var = time_vars[anchor].get(ds)
                o_var = time_vars[other].get(ds)
                if a_var is not None and o_var is not None:
                    model.Add(a_var == o_var).OnlyEnforceIf(common_assump)
                elif a_var is not None:
                    model.Add(a_var == 0).OnlyEnforceIf(common_assump)
                elif o_var is not None:
                    model.Add(o_var == 0).OnlyEnforceIf(common_assump)

    model.AddAssumptions(assumptions)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 2.0
    solver.parameters.num_search_workers = 1
    code = solver.Solve(model)
    if solver.StatusName(code) != "INFEASIBLE":
        return []

    core_lits = list(solver.SufficientAssumptionsForInfeasibility())
    core_sections: list[str] = []
    core_rest_sections: list[str] = []
    involves_rooms = False
    involves_common = False
    for lit in core_lits:
        info = label_by_lit.get(lit)
        if not info:
            continue
        kind, val = info
        if kind == "section":
            core_sections.append(val)
        elif kind == "rest":
            core_rest_sections.append(val)
        elif kind == "rooms":
            involves_rooms = True
        elif kind == "common":
            involves_common = True

    lines: list[str] = []
    affected = sorted(set(core_sections) | set(core_rest_sections))
    if affected:
        sec_list = ", ".join(affected[:12]) + (
            f" (+{len(affected) - 12} more)" if len(affected) > 12 else ""
        )
        causes: list[str] = []
        suggestions: list[str] = []
        if core_rest_sections:
            causes.append(f"the hard {min_rest}-free-day rest rule")
            suggestions.append("add more exam days or approve a rest-day exception for a specific exam")
        if involves_rooms:
            causes.append("available exam hall count/capacity in their usual time slot")
            suggestions.append("add exam halls or assign selected exams to an exception time (4:00)")
        if involves_common:
            causes.append("common-course synchronization across sections")
            suggestions.append("check common-course groups and pinned dates/shifts")
        cause_txt = " and ".join(causes) if causes else "combined date, shift, and room constraints"
        sugg_txt = "; ".join(suggestions) if suggestions else "add more exam days or adjust room/shift constraints"
        lines.append(
            f"Sections that could not fit: {sec_list} — blocked by {cause_txt}. "
            f"What you can change: {sugg_txt}."
        )
    return lines


def diagnose_exam_infeasibility(
    data: ExamImportData,
    *,
    run_assumption_core: bool = True,
) -> tuple[str, ...]:
    """Produce actionable diagnostics naming sections that cannot fit and what the officer can change.

    Never relaxes any rule.
    """
    days = effective_exam_days(data)
    slots = data.slots
    rooms = sorted(data.rooms.values(), key=lambda r: r.code)
    use_eth = bool(data.settings.use_ethiopian_clock)

    allowed_days_all, allowed_slots_all, exam_req_caps, _fitting_all, domain_diags = (
        _validate_exam_domains(data, days, slots, rooms)
    )
    notes: list[str] = list(domain_diags)

    # 1. Section exam count vs available exam days (accounting for hard min_rest_days and early pinned days!)
    normal_days = tuple(data.settings.exam_days)
    sec_strict_count: dict[str, int] = defaultdict(int)
    sec_total_count: dict[str, int] = defaultdict(int)
    sec_early_days: dict[str, list[str]] = defaultdict(list)
    for exam in data.exams:
        fday = (exam.fixed_day or "").strip()
        is_early = bool(fday and is_early_exam_date(fday, normal_days))
        for sc in exam.section_codes:
            sk = normalize_key(sc)
            sec_total_count[sk] += 1
            if not exam.rest_day_exception:
                sec_strict_count[sk] += 1
            if is_early and not any(same_exam_day(d, fday) for d in sec_early_days[sk]):
                sec_early_days[sk].append(fday)

    min_rest = max(0, int(data.settings.min_rest_days))
    over_total: list[str] = []
    over_spaced: list[str] = []
    for sk, total in sorted(sec_total_count.items()):
        sec_obj = data.sections.get(sk)
        sec_disp = sec_obj.code if sec_obj is not None else sk
        sec_days = tuple(sec_early_days.get(sk, [])) + normal_days
        max_days_sec = len(sec_days)
        max_spaced_sec = (
            max_spaced_exams_in_days(sec_days, min_rest)
            if (min_rest > 0 and data.settings.min_rest_days_hard)
            else max_days_sec
        )
        if total > max_days_sec:
            over_total.append(f"{sec_disp} ({total} exams)")
        elif min_rest > 0 and data.settings.min_rest_days_hard and sec_strict_count[sk] > max_spaced_sec:
            over_spaced.append(f"{sec_disp} ({sec_strict_count[sk]} exams)")

    max_days_any = len(normal_days)
    max_spaced = (
        max_spaced_exams_in_days(normal_days, min_rest)
        if (min_rest > 0 and data.settings.min_rest_days_hard)
        else max_days_any
    )

    if over_total:
        notes.append(
            f"Too few exam days ({max_days_any} day(s)) for 1 exam/section/day — "
            f"sections that don't fit: {', '.join(over_total)}. "
            "What you can change: add more exam days in Days, Slots & Halls."
        )
    if over_spaced:
        notes.append(
            f"Not enough exam days for at least {min_rest} free day(s) between exams "
            f"(current {max_days_any} exam days hold at most {max_spaced} spaced exams per section) — "
            f"sections that don't fit: {', '.join(over_spaced)}. "
            "What you can change: add more exam days, or explicitly approve a rest-day exception on specific exam(s)."
        )

    # 2. Pinned (fixed_day) conflicts on the same section or violating min_rest_days
    pinned_by_sec: dict[str, list[tuple[int, str, str, bool]]] = defaultdict(list)
    day_index = {normalize_key(d): idx for idx, d in enumerate(days)}
    day_pos = exam_day_positions(days)
    for exam in data.exams:
        if exam.fixed_day and exam.fixed_day.strip():
            dk = normalize_key(exam.fixed_day)
            if dk in day_index:
                for sc in exam.section_codes:
                    pinned_by_sec[normalize_key(sc)].append(
                        (day_index[dk], exam.fixed_day, exam.course_code or exam.code, exam.rest_day_exception)
                    )
    for sk, items in sorted(pinned_by_sec.items()):
        sec_disp = data.sections[sk].code if sk in data.sections else sk
        items_sorted = sorted(items, key=lambda x: day_pos[x[0]])
        for i in range(len(items_sorted) - 1):
            d1, lbl1, c1, exc1 = items_sorted[i]
            d2, lbl2, c2, exc2 = items_sorted[i + 1]
            if d1 == d2:
                notes.append(
                    f"Section {sec_disp} has two exams pinned to the same day {lbl1} ({c1} and {c2}). "
                    "Unpin one of them or move it to another day."
                )
            elif min_rest > 0 and data.settings.min_rest_days_hard and not (exc1 or exc2):
                rest = abs(day_pos[d2] - day_pos[d1]) - 1
                if rest < min_rest:
                    notes.append(
                        f"Section {sec_disp} has pinned exams {c1} ({lbl1}) and {c2} ({lbl2}) with only "
                        f"{rest} free day(s) between them (requires {min_rest}). "
                        "Move one pinned date or approve a rest-day exception."
                    )

    # 3. Room capacity / hall count bottlenecks per single-slot group and per common group
    slot_exams: dict[int, list[int]] = defaultdict(list)
    for e_idx, s_list in enumerate(allowed_slots_all):
        if len(s_list) == 1:
            slot_exams[s_list[0]].append(e_idx)

    for s_idx, e_indices in sorted(slot_exams.items()):
        sl = slots[s_idx]
        t_lbl = slot_display_clock(sl, use_ethiopian_clock=use_eth)
        thresholds = sorted({exam_req_caps[i] for i in e_indices}, reverse=True)
        for thresh in thresholds:
            demanding_idxs = [i for i in e_indices if exam_req_caps[i] >= thresh]
            supply = len(days) * sum(1 for r in rooms if r.capacity >= thresh)
            if len(demanding_idxs) > supply:
                secs = sorted(
                    {sc for i in demanding_idxs for sc in data.exams[i].section_codes}
                )
                hall_cnt = sum(1 for r in rooms if r.capacity >= thresh)
                notes.append(
                    f"Time {t_lbl} needs {len(demanding_idxs)} exam hall-slot(s) of capacity >= {thresh} "
                    f"(sections: {', '.join(secs[:10])}{'...' if len(secs) > 10 else ''}), "
                    f"but only {hall_cnt} hall(s) x {len(days)} day(s) = {supply} hall-slot(s) exist. "
                    "What you can change: add exam halls, add more exam days, or assign selected exams to 4:00."
                )
                break

    # Common group simultaneous hall check
    common_groups: dict[str, list[int]] = defaultdict(list)
    for e_idx, exam in enumerate(data.exams):
        if exam.common_group.strip():
            common_groups[normalize_key(exam.common_group)].append(e_idx)
    for gk, members in sorted(common_groups.items()):
        if len(members) < 2:
            continue
        cg_name = data.exams[members[0]].common_group
        # Check common slot intersection
        common_slot_set = set(allowed_slots_all[members[0]])
        for m in members[1:]:
            common_slot_set &= set(allowed_slots_all[m])
        if not common_slot_set and not domain_diags:
            secs = sorted({sc for m in members for sc in data.exams[m].section_codes})
            notes.append(
                f"Common exam group '{cg_name}' (sections {', '.join(secs)}) has no shared legal time slot. "
                "Assign one common time slot for all sections in this group."
            )
            continue
        thresholds = sorted({exam_req_caps[m] for m in members}, reverse=True)
        for thresh in thresholds:
            need = sum(1 for m in members if exam_req_caps[m] >= thresh)
            avail = sum(1 for r in rooms if r.capacity >= thresh)
            if need > avail:
                secs = sorted({sc for m in members if exam_req_caps[m] >= thresh for sc in data.exams[m].section_codes})
                notes.append(
                    f"Common exam group '{cg_name}' needs {need} simultaneous hall(s) of capacity >= {thresh} "
                    f"(sections: {', '.join(secs)}), but only {avail} fitting hall(s) exist. "
                    "Add more exam halls or adjust hall capacities."
                )
                break

    # 4. External cross-faculty blockers
    notes.extend(_exam_external_blocker_diagnostics(data))

    # 5. If no specific analytical bottleneck was already identified, run CP-SAT assumption core
    if run_assumption_core and not notes and not domain_diags:
        notes.extend(
            _diagnose_with_cpsat_assumptions(
                data, days, slots, rooms, allowed_days_all, allowed_slots_all, exam_req_caps
            )
        )

    if not notes:
        notes.append(_INFEASIBLE_MSG)
    return tuple(dict.fromkeys(notes))


def _solve_rooms_for_schedule(
    data: ExamImportData,
    chosen_time: list[tuple[int, int]],
    exam_req_caps: list[int],
    rooms: list[ExamRoom],
    *,
    time_limit_seconds: float,
    seed: int,
    cancel_event: threading.Event | None,
) -> tuple[str, list[str] | None, float]:
    """Stage B: assign optimal rooms given fixed (day_idx, slot_idx) per exam."""
    days = effective_exam_days(data)
    slots = data.slots
    default_dur = int(data.settings.exam_duration_minutes)
    cliques = _overlapping_cliques(slots, default_dur)
    room_ext, _invig_ext = (
        _index_exam_external_bookings(data)
        if getattr(data, "external_bookings", ())
        else ({}, {})
    )
    model = cp_model.CpModel()
    room_vars: list[dict[str, cp_model.IntVar]] = []
    sec_exam_indices: dict[str, list[int]] = defaultdict(list)

    for e_idx, exam in enumerate(data.exams):
        req_cap = exam_req_caps[e_idx]
        d_idx, s_idx = chosen_time[e_idx]
        for sec in exam.section_codes:
            sec_exam_indices[normalize_key(sec)].append(e_idx)
        r_map: dict[str, cp_model.IntVar] = {}
        for room in rooms:
            if room.capacity < req_cap:
                continue
            if room_ext and _is_ext_blocked(room_ext, room.code, days[d_idx], slots[s_idx], default_dur):
                continue
            r_map[room.code] = model.NewBoolVar(f"er_{e_idx}_{room.code}")
        if not r_map:
            return "INFEASIBLE", None, 0.0
        model.AddExactlyOne(list(r_map.values()))
        room_vars.append(r_map)

    # No two exams may share a room during the same or overlapping slot clique
    by_day_slot: dict[tuple[int, int], list[int]] = defaultdict(list)
    for e_idx, (d_idx, s_idx) in enumerate(chosen_time):
        by_day_slot[(d_idx, s_idx)].append(e_idx)

    active_days = sorted({d_idx for d_idx, _s_idx in by_day_slot})
    for d_idx in active_days:
        for clique in cliques:
            group = [
                e_idx
                for s_idx in clique
                for e_idx in by_day_slot.get((d_idx, s_idx), ())
            ]
            if len(group) <= 1:
                continue
            for room in rooms:
                present = [
                    room_vars[e_idx][room.code]
                    for e_idx in group
                    if room.code in room_vars[e_idx]
                ]
                if len(present) > 1:
                    model.AddAtMostOne(present)

    # Objective: room stability per section (prefer ONE room across all exams) + tiny home-room tie-break
    terms: list[object] = []
    w_room = int(data.settings.w_exam_room_stability)
    if w_room > 0:
        for sec_k in sorted(sec_exam_indices):
            e_indices = sec_exam_indices[sec_k]
            sec_obj = data.sections.get(sec_k)
            home_k = normalize_key(sec_obj.home_room) if (sec_obj and sec_obj.home_room) else ""
            if len(e_indices) >= 2:
                used_flags: list[cp_model.IntVar] = []
                for room in rooms:
                    rvars = [
                        room_vars[e_idx][room.code]
                        for e_idx in e_indices
                        if room.code in room_vars[e_idx]
                    ]
                    if not rvars:
                        continue
                    flag = model.NewBoolVar(f"exroom_{sec_k}_{room.code}")
                    for rv in rvars:
                        model.Add(rv <= flag)
                    used_flags.append(flag)
                if len(used_flags) > 1:
                    terms.append(w_room * (sum(used_flags) - 1))
            if home_k:
                for e_idx in e_indices:
                    for rc, rv in room_vars[e_idx].items():
                        if normalize_key(rc) != home_k:
                            terms.append(rv)

    if terms:
        model.Minimize(sum(terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.5, float(time_limit_seconds))
    solver.parameters.num_search_workers = _worker_count()
    solver.parameters.random_seed = seed
    code = _solve_exam_with_cancel(solver, model, cancel_event)
    status = solver.StatusName(code)
    if status not in {"OPTIMAL", "FEASIBLE"}:
        return status, None, 0.0

    assigned = [
        next(rc for rc, v in room_vars[e_idx].items() if solver.Value(v) == 1)
        for e_idx in range(len(data.exams))
    ]
    return status, assigned, float(solver.ObjectiveValue()) if terms else 0.0


def solve_exams_joint(
    data: ExamImportData,
    *,
    time_limit_seconds: float | None = None,
    random_seed: int | None = None,
    cancel_event: threading.Event | None = None,
) -> ExamSolveResult:
    """Solve the full joint (day, slot, room) exam CP-SAT model."""
    started = monotonic()
    limit = max(0.25, float(time_limit_seconds or data.settings.solver_time_limit_seconds))
    seed = (
        int(random_seed)
        if random_seed is not None
        else (
            data.settings.random_seed
            if data.settings.random_seed is not None
            else draw_seed()
        )
    )

    days = effective_exam_days(data)
    slots = data.slots
    rooms = sorted(data.rooms.values(), key=lambda r: r.code)
    default_dur = int(data.settings.exam_duration_minutes)

    if not data.exams:
        return ExamSolveResult("OPTIMAL", (), int((monotonic() - started) * 1000), 0.0, (), seed)

    allowed_days_all, allowed_slots_all, _req_caps, fitting_rooms_all, diagnostics = (
        _validate_exam_domains(data, days, slots, rooms)
    )
    if diagnostics:
        return ExamSolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            tuple(diagnostics),
            seed,
        )

    has_ext = bool(getattr(data, "external_bookings", ()))
    room_ext, invig_ext = _index_exam_external_bookings(data) if has_ext else ({}, {})

    model = cp_model.CpModel()
    time_vars: list[dict[tuple[int, int], cp_model.IntVar]] = []
    assign_vars: list[dict[tuple[int, int, str], cp_model.IntVar]] = []
    sec_day_all_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    sec_day_strict_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    invig_slot_vars: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    room_slot_vars: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    sec_exam_room_vars: dict[tuple[str, str], list[cp_model.IntVar]] = defaultdict(list)

    for e_idx, exam in enumerate(data.exams):
        t_map: dict[tuple[int, int], cp_model.IntVar] = {}
        x_map: dict[tuple[int, int, str], cp_model.IntVar] = {}
        ext_holders: set[str] = set()
        for d_idx in allowed_days_all[e_idx]:
            for s_idx in allowed_slots_all[e_idx]:
                if invig_ext:
                    blocked_inv = False
                    for inv_name in exam.invigilators:
                        holders = _ext_block_holders(
                            invig_ext, inv_name, days[d_idx], slots[s_idx], default_dur
                        )
                        if holders:
                            blocked_inv = True
                            ext_holders.update(holders)
                    if blocked_inv:
                        continue
                avail_rooms_here: list[ExamRoom] = []
                for room in fitting_rooms_all[e_idx]:
                    if room_ext:
                        r_holders = _ext_block_holders(
                            room_ext, room.code, days[d_idx], slots[s_idx], default_dur
                        )
                        if r_holders:
                            ext_holders.update(r_holders)
                            continue
                    avail_rooms_here.append(room)
                if not avail_rooms_here:
                    continue
                tv = model.NewBoolVar(f"jt_{e_idx}_{d_idx}_{s_idx}")
                t_map[(d_idx, s_idx)] = tv
                r_vars_here: list[cp_model.IntVar] = []
                for room in avail_rooms_here:
                    xv = model.NewBoolVar(f"jx_{e_idx}_{d_idx}_{s_idx}_{room.code}")
                    x_map[(d_idx, s_idx, room.code)] = xv
                    r_vars_here.append(xv)
                    room_slot_vars[(room.code, d_idx, s_idx)].append(xv)
                    for sec in exam.section_codes:
                        sec_exam_room_vars[(normalize_key(sec), room.code)].append(xv)
                model.Add(sum(r_vars_here) == tv)
                for sec in exam.section_codes:
                    sk = normalize_key(sec)
                    sec_day_all_vars[(sk, d_idx)].append(tv)
                    if not exam.rest_day_exception:
                        sec_day_strict_vars[(sk, d_idx)].append(tv)
                for inv_name in exam.invigilators:
                    invig_slot_vars[(normalize_key(inv_name), d_idx, s_idx)].append(tv)
        if not t_map:
            holder_note = (
                f" External bookings held by: {', '.join(sorted(ext_holders))}."
                if ext_holders
                else ""
            )
            return ExamSolveResult(
                "INFEASIBLE",
                (),
                int((monotonic() - started) * 1000),
                None,
                (
                    f"Exam '{exam.code}' ({exam.course_name}) has no available "
                    f"(day, slot, room) after excluding other faculties' published bookings.{holder_note}",
                ),
                seed,
            )
        model.AddExactlyOne(list(t_map.values()))
        time_vars.append(t_map)
        assign_vars.append(x_map)

    # 1. At most one exam per section per day
    for bucket in sec_day_all_vars.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)

    cliques = _overlapping_cliques(slots, default_dur)

    # 2. Invigilator no-overlap across every maximal overlap clique
    invig_keys = {ik for ik, _d, _s in invig_slot_vars}
    for ik in invig_keys:
        for d_idx in range(len(days)):
            for clique in cliques:
                bucket = [
                    v
                    for s_idx in clique
                    for v in invig_slot_vars.get((ik, d_idx, s_idx), ())
                ]
                if len(bucket) > 1:
                    model.AddAtMostOne(bucket)

    # 3. Room no-overlap across every maximal overlap clique (no room sharing)
    for room in rooms:
        for d_idx in range(len(days)):
            for clique in cliques:
                bucket = [
                    v
                    for s_idx in clique
                    for v in room_slot_vars.get((room.code, d_idx, s_idx), ())
                ]
                if len(bucket) > 1:
                    model.AddAtMostOne(bucket)

    # 4. Common course sync
    common_groups: dict[str, list[int]] = defaultdict(list)
    for e_idx, exam in enumerate(data.exams):
        if exam.common_group.strip():
            common_groups[normalize_key(exam.common_group)].append(e_idx)
    for members in common_groups.values():
        if len(members) < 2:
            continue
        anchor = members[0]
        for other in members[1:]:
            for ds in set(time_vars[anchor].keys()) | set(time_vars[other].keys()):
                a_var = time_vars[anchor].get(ds)
                o_var = time_vars[other].get(ds)
                if a_var is not None and o_var is not None:
                    model.Add(a_var == o_var)
                elif a_var is not None:
                    model.Add(a_var == 0)
                elif o_var is not None:
                    model.Add(o_var == 0)

    # 5. Combined objective: rest-day spacing + room stability (NO slot balance preference)
    obj_terms = _add_spacing_terms(model, data, days, sec_day_strict_vars, sec_day_all_vars)
    w_room = int(data.settings.w_exam_room_stability)
    if w_room > 0:
        sec_exam_counts: dict[str, int] = defaultdict(int)
        for exam in data.exams:
            for sec in exam.section_codes:
                sec_exam_counts[normalize_key(sec)] += 1
        for sec_k in sorted(sec_exam_counts):
            if sec_exam_counts[sec_k] < 2:
                continue
            used_flags: list[cp_model.IntVar] = []
            for room in rooms:
                rvars = sec_exam_room_vars.get((sec_k, room.code))
                if not rvars:
                    continue
                flag = model.NewBoolVar(f"jroom_{sec_k}_{room.code}")
                for rv in rvars:
                    model.Add(rv <= flag)
                used_flags.append(flag)
            if len(used_flags) > 1:
                obj_terms.append(w_room * (sum(used_flags) - 1))

    if obj_terms:
        model.Minimize(sum(obj_terms))

    if cancel_event is not None and cancel_event.is_set():
        return ExamSolveResult(
            "CANCELLED",
            (),
            int((monotonic() - started) * 1000),
            None,
            ("Exam generation was cancelled.",),
            seed,
            cancelled=True,
        )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = limit
    solver.parameters.num_search_workers = _worker_count()
    solver.parameters.random_seed = seed
    code = _solve_exam_with_cancel(solver, model, cancel_event)
    runtime_ms = int((monotonic() - started) * 1000)

    if cancel_event is not None and cancel_event.is_set():
        return ExamSolveResult(
            "CANCELLED",
            (),
            runtime_ms,
            None,
            ("Exam generation was cancelled.",),
            seed,
            cancelled=True,
        )

    status = solver.StatusName(code)
    if status == "INFEASIBLE":
        return ExamSolveResult(
            "INFEASIBLE",
            (),
            runtime_ms,
            None,
            diagnose_exam_infeasibility(data),
            seed,
        )
    if status not in {"OPTIMAL", "FEASIBLE"}:
        return ExamSolveResult("UNKNOWN", (), runtime_ms, None, (_TIMEOUT_MSG,), seed)

    placements: list[ExamPlacement] = []
    for e_idx, exam in enumerate(data.exams):
        d_idx, s_idx, room_code = next(
            key for key, v in assign_vars[e_idx].items() if solver.Value(v) == 1
        )
        placements.append(
            ExamPlacement(
                exam_code=exam.code,
                day=days[d_idx],
                slot_code=slots[s_idx].code,
                room_code=room_code,
            )
        )
    return ExamSolveResult(
        status,
        _sort_placements(placements, days, slots),
        runtime_ms,
        float(solver.ObjectiveValue()) if obj_terms else 0.0,
        (),
        seed,
    )


def solve_exams(
    data: ExamImportData,
    *,
    time_limit_seconds: int | None = None,
    random_seed: int | None = None,
    cancel_event: threading.Event | None = None,
) -> ExamSolveResult:
    """Solve the BDU exam schedule with two-stage CP-SAT and joint-model fallback."""
    started = monotonic()
    limit = max(1, int(time_limit_seconds or data.settings.solver_time_limit_seconds))
    seed = (
        int(random_seed)
        if random_seed is not None
        else (
            data.settings.random_seed
            if data.settings.random_seed is not None
            else draw_seed()
        )
    )

    days = effective_exam_days(data)
    slots = data.slots
    rooms = sorted(data.rooms.values(), key=lambda r: r.code)
    default_dur = int(data.settings.exam_duration_minutes)

    if not data.exams:
        return ExamSolveResult("OPTIMAL", (), int((monotonic() - started) * 1000), 0.0, (), seed)

    allowed_days_all, allowed_slots_all, exam_req_caps, _fitting_all, diagnostics = (
        _validate_exam_domains(data, days, slots, rooms)
    )
    if diagnostics:
        return ExamSolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            tuple(diagnostics),
            seed,
        )

    has_ext = bool(getattr(data, "external_bookings", ()))
    room_ext, invig_ext = _index_exam_external_bookings(data) if has_ext else ({}, {})

    model = cp_model.CpModel()
    time_vars: list[dict[tuple[int, int], cp_model.IntVar]] = []
    sec_day_all_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    sec_day_strict_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    invig_slot_vars: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)

    for e_idx, exam in enumerate(data.exams):
        req_cap = exam_req_caps[e_idx]
        t_map: dict[tuple[int, int], cp_model.IntVar] = {}
        ext_holders: set[str] = set()
        for d_idx in allowed_days_all[e_idx]:
            for s_idx in allowed_slots_all[e_idx]:
                if invig_ext:
                    blocked_inv = False
                    for inv_name in exam.invigilators:
                        holders = _ext_block_holders(
                            invig_ext, inv_name, days[d_idx], slots[s_idx], default_dur
                        )
                        if holders:
                            blocked_inv = True
                            ext_holders.update(holders)
                    if blocked_inv:
                        continue
                if room_ext:
                    has_free_room = False
                    for r in rooms:
                        if r.capacity < req_cap:
                            continue
                        r_holders = _ext_block_holders(
                            room_ext, r.code, days[d_idx], slots[s_idx], default_dur
                        )
                        if r_holders:
                            ext_holders.update(r_holders)
                        else:
                            has_free_room = True
                    if not has_free_room:
                        continue
                tv = model.NewBoolVar(f"et_{e_idx}_{d_idx}_{s_idx}")
                t_map[(d_idx, s_idx)] = tv
                for sec in exam.section_codes:
                    sk = normalize_key(sec)
                    sec_day_all_vars[(sk, d_idx)].append(tv)
                    if not exam.rest_day_exception:
                        sec_day_strict_vars[(sk, d_idx)].append(tv)
                for inv_name in exam.invigilators:
                    invig_slot_vars[(normalize_key(inv_name), d_idx, s_idx)].append(tv)
        if not t_map:
            holder_note = (
                f" External bookings held by: {', '.join(sorted(ext_holders))}."
                if ext_holders
                else ""
            )
            return ExamSolveResult(
                "INFEASIBLE",
                (),
                int((monotonic() - started) * 1000),
                None,
                (
                    f"Exam '{exam.code}' ({exam.course_name}) has no available "
                    f"(day, slot, room) after excluding other faculties' published bookings.{holder_note}",
                ),
                seed,
            )
        model.AddExactlyOne(list(t_map.values()))
        time_vars.append(t_map)

    # 1. Hard: at most one exam per section per day
    for bucket in sec_day_all_vars.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)

    cliques = _overlapping_cliques(slots, default_dur)

    # 2. Hard: invigilator clashes & maximal overlap cliques
    invig_keys = {ik for ik, _d, _s in invig_slot_vars}
    for ik in invig_keys:
        for d_idx in range(len(days)):
            for clique in cliques:
                bucket = [
                    v
                    for s_idx in clique
                    for v in invig_slot_vars.get((ik, d_idx, s_idx), ())
                ]
                if len(bucket) > 1:
                    model.AddAtMostOne(bucket)

    # 3. Hard: exact Hall room-capacity tier bounds per (day, maximal overlap clique)
    cap_thresholds = sorted(set(exam_req_caps))
    for d_idx in range(len(days)):
        for clique in cliques:
            for thresh in cap_thresholds:
                if room_ext:
                    avail_rooms = sum(
                        1
                        for r in rooms
                        if r.capacity >= thresh
                        and any(
                            not _is_ext_blocked(room_ext, r.code, days[d_idx], slots[s_idx], default_dur)
                            for s_idx in clique
                        )
                    )
                else:
                    avail_rooms = sum(1 for r in rooms if r.capacity >= thresh)
                demanding = [
                    time_vars[e_idx][(d_idx, s_idx)]
                    for e_idx in range(len(data.exams))
                    if exam_req_caps[e_idx] >= thresh
                    for s_idx in clique
                    if (d_idx, s_idx) in time_vars[e_idx]
                ]
                if len(demanding) > avail_rooms:
                    model.Add(sum(demanding) <= avail_rooms)

    # 4. Hard: common course synchronization
    common_groups: dict[str, list[int]] = defaultdict(list)
    for e_idx, exam in enumerate(data.exams):
        if exam.common_group.strip():
            common_groups[normalize_key(exam.common_group)].append(e_idx)
    for members in common_groups.values():
        if len(members) < 2:
            continue
        anchor = members[0]
        for other in members[1:]:
            for ds in set(time_vars[anchor].keys()) | set(time_vars[other].keys()):
                a_var = time_vars[anchor].get(ds)
                o_var = time_vars[other].get(ds)
                if a_var is not None and o_var is not None:
                    model.Add(a_var == o_var)
                elif a_var is not None:
                    model.Add(a_var == 0)
                elif o_var is not None:
                    model.Add(o_var == 0)

    # 5. Calendar-aware rest-day spacing & hard min_rest_days (NO slot balance preference)
    time_terms = _add_spacing_terms(model, data, days, sec_day_strict_vars, sec_day_all_vars)
    if time_terms:
        model.Minimize(sum(time_terms))

    if cancel_event is not None and cancel_event.is_set():
        return ExamSolveResult(
            "CANCELLED",
            (),
            int((monotonic() - started) * 1000),
            None,
            ("Exam generation was cancelled.",),
            seed,
            cancelled=True,
        )

    # Solve Stage A (Time & shift assignment)
    stage_a_limit = max(0.5, float(limit) * 0.5)
    solver_a = cp_model.CpSolver()
    solver_a.parameters.max_time_in_seconds = stage_a_limit
    solver_a.parameters.num_search_workers = _worker_count()
    solver_a.parameters.random_seed = seed
    code_a = _solve_exam_with_cancel(solver_a, model, cancel_event)
    status_a = solver_a.StatusName(code_a)

    if cancel_event is not None and cancel_event.is_set():
        return ExamSolveResult(
            "CANCELLED",
            (),
            int((monotonic() - started) * 1000),
            None,
            ("Exam generation was cancelled.",),
            seed,
            cancelled=True,
        )

    if status_a == "INFEASIBLE":
        return ExamSolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            diagnose_exam_infeasibility(data),
            seed,
        )
    if status_a not in {"OPTIMAL", "FEASIBLE"}:
        return ExamSolveResult(
            "UNKNOWN",
            (),
            int((monotonic() - started) * 1000),
            None,
            (_TIMEOUT_MSG,),
            seed,
        )

    chosen_time = [
        next(ds for ds, v in time_vars[e_idx].items() if solver_a.Value(v) == 1)
        for e_idx in range(len(data.exams))
    ]
    time_obj = float(solver_a.ObjectiveValue()) if time_terms else 0.0

    # Solve Stage B (Optimal room assignment with room stability)
    remaining_after_a = float(limit) - (monotonic() - started)
    stage_b_limit = max(0.5, remaining_after_a * 0.5)
    status_b, chosen_rooms, room_obj = _solve_rooms_for_schedule(
        data,
        chosen_time,
        exam_req_caps,
        rooms,
        time_limit_seconds=stage_b_limit,
        seed=seed,
        cancel_event=cancel_event,
    )

    if cancel_event is not None and cancel_event.is_set():
        return ExamSolveResult(
            "CANCELLED",
            (),
            int((monotonic() - started) * 1000),
            None,
            ("Exam generation was cancelled.",),
            seed,
            cancelled=True,
        )

    if status_b in {"OPTIMAL", "FEASIBLE"} and chosen_rooms is not None:
        runtime_ms = int((monotonic() - started) * 1000)
        final_status = (
            "STAGE_OPTIMAL"
            if (status_a == "OPTIMAL" and status_b == "OPTIMAL")
            else "FEASIBLE"
        )
        placements = [
            ExamPlacement(
                exam_code=exam.code,
                day=days[chosen_time[e_idx][0]],
                slot_code=slots[chosen_time[e_idx][1]].code,
                room_code=chosen_rooms[e_idx],
            )
            for e_idx, exam in enumerate(data.exams)
        ]
        return ExamSolveResult(
            final_status,
            _sort_placements(placements, days, slots),
            runtime_ms,
            time_obj + room_obj,
            (),
            seed,
        )

    # Joint fallback whenever Stage B fails after Stage A succeeds
    fallback_remaining = float(limit) - (monotonic() - started)
    if fallback_remaining <= 0.05:
        return ExamSolveResult(
            "UNKNOWN",
            (),
            int((monotonic() - started) * 1000),
            None,
            (_TIMEOUT_MSG,),
            seed,
        )

    fallback = solve_exams_joint(
        data,
        time_limit_seconds=fallback_remaining,
        random_seed=seed,
        cancel_event=cancel_event,
    )
    total_ms = int((monotonic() - started) * 1000)
    return ExamSolveResult(
        fallback.status,
        fallback.placements,
        total_ms,
        fallback.objective_value,
        fallback.diagnostics,
        fallback.seed,
        cancelled=fallback.cancelled,
    )

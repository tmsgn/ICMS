"""CP-SAT exam schedule solver for BDU faculties.

Uses a two-stage Hall-certified CP-SAT decomposition with an automatic joint
time+room CP-SAT fallback:
  - Stage A (Time & shift assignment): assigns (day, slot) per exam subject to
    1 exam/section/day, common-course sync, allowed shifts, invigilator clashes
    and maximal overlapping slot cliques, calendar-aware rest days, and exact
    Hall room-capacity tier bounds per (day, maximal overlapping slot clique).
  - Stage B (Room assignment): given the Stage A time schedule, assigns rooms
    subject to capacity, room clash/overlap exclusion, and soft per-section
    room stability (``w_exam_room_stability``).
  - Joint fallback: whenever Stage B fails after Stage A succeeds (and the run
    was not cancelled), the solver runs ``solve_exams_joint`` over the full
    (day, slot, room) model within the remaining time limit. ``INFEASIBLE`` is
    returned only if the joint model (or Stage A's necessary constraints) proves
    it; if time runs out, ``UNKNOWN`` is returned with a plain message.

Status semantics:
  - ``STAGE_OPTIMAL``: Stage A proved optimal spacing and Stage B proved optimal
    room stability for those fixed times (lexicographic / two-stage optimal).
  - ``OPTIMAL``: The joint time+room model proved global optimality across both
    spacing and room stability (or the exam list was empty).
  - ``FEASIBLE``: Valid schedule found, optimality not proven.
  - ``INFEASIBLE``: Proven no valid schedule satisfies all hard rules.
  - ``UNKNOWN``: Time limit reached before a valid schedule or proof was found.
  - ``CANCELLED``: Cancelled via ``cancel_event``.

Confirmed hard rules:
  - At most ONE exam per section per day.
  - Common courses (sharing a ``common_group``) MUST share the exact same
    exam day and time slot across all sections.
  - Two exams NEVER share a room at the same or overlapping time.
  - Room capacity >= required capacity (explicit ``min_capacity`` or derived
    from section enrollment x ``seating_ratio``).
  - Optional per-exam ``allowed_slot_codes`` (shift rule).
  - No invigilator double-booking or time-interval overlap; respects available days.
  - Optional hard ``min_rest_days`` using real Ethiopian calendar day gaps.
Soft goals:
  - Room stability per section (``w_exam_room_stability``: prefer one room across all exams).
  - Calendar-aware rest-day spacing (avoid true consecutive calendar days / soft ``min_rest_days``).
  - Balanced shift usage across slots overall and per day (``w_exam_slot_balance``).
"""

from __future__ import annotations

from collections import defaultdict
import os
import threading
from time import monotonic

from ortools.sat.python import cp_model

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
    exam_day_positions,
    slot_time_window,
)
from .validator import _booking_overlaps_slot, _canonical_exam_day_key

_TIMEOUT_MSG = (
    "Exam solver reached its time limit before finding a valid schedule. "
    "Try increasing the time limit or relaxing constraints."
)
_INFEASIBLE_MSG = (
    "No valid exam schedule could satisfy all hard constraints "
    "(1 exam/section/day, common courses at same date & time, room capacity, "
    "allowed shifts, time overlaps, rest days, invigilators)."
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

    # For an interval graph, every maximal clique equals the active set at some interval start.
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

    for exam in data.exams:
        exam_diag_added = False
        allowed_day_indices = list(range(len(days)))
        for inv_name in exam.invigilators:
            inv = data.invigilators.get(normalize_key(inv_name))
            if inv is not None and inv.available_days:
                inv_days = {normalize_key(d) for d in inv.available_days}
                allowed_day_indices = [
                    d_idx
                    for d_idx in allowed_day_indices
                    if normalize_key(days[d_idx]) in inv_days
                ]

        if exam.fixed_day and exam.fixed_day.strip():
            pinned_day_key = normalize_key(exam.fixed_day)
            matching_days = [
                d_idx for d_idx, d in enumerate(days) if normalize_key(d) == pinned_day_key
            ]
            if not matching_days:
                diagnostics.append(
                    f"Exam '{exam.code}' ({exam.course_name}) is pinned to day '{exam.fixed_day}', "
                    "which is not in exam_days."
                )
                allowed_day_indices = []
                exam_diag_added = True
            else:
                intersected_days = [d_idx for d_idx in allowed_day_indices if d_idx in matching_days]
                if not intersected_days:
                    diagnostics.append(
                        f"Exam '{exam.code}' ({exam.course_name}) is pinned to day '{exam.fixed_day}', "
                        "which conflicts with its invigilator availability."
                    )
                    exam_diag_added = True
                allowed_day_indices = intersected_days

        if exam.allowed_slot_codes:
            allowed_slot_keys = {normalize_key(c) for c in exam.allowed_slot_codes}
            allowed_slot_indices = [
                s_idx
                for s_idx, slot in enumerate(slots)
                if normalize_key(slot.code) in allowed_slot_keys
            ]
        else:
            allowed_slot_indices = list(range(len(slots)))

        if exam.fixed_slot_code and exam.fixed_slot_code.strip():
            pinned_slot_key = normalize_key(exam.fixed_slot_code)
            matching_slots = [
                s_idx for s_idx, s in enumerate(slots) if normalize_key(s.code) == pinned_slot_key
            ]
            if not matching_slots:
                diagnostics.append(
                    f"Exam '{exam.code}' ({exam.course_name}) is pinned to slot '{exam.fixed_slot_code}', "
                    "which is not in exam slots."
                )
                allowed_slot_indices = []
                exam_diag_added = True
            else:
                intersected_slots = [s_idx for s_idx in allowed_slot_indices if s_idx in matching_slots]
                if not intersected_slots:
                    diagnostics.append(
                        f"Exam '{exam.code}' ({exam.course_name}) is pinned to slot '{exam.fixed_slot_code}', "
                        "which conflicts with its allowed_slot_codes."
                    )
                    exam_diag_added = True
                allowed_slot_indices = intersected_slots

        req_cap = effective_exam_capacity(exam, data)
        fitting_rooms = [r for r in rooms if r.capacity >= req_cap]
        if not exam_diag_added and (not allowed_day_indices or not allowed_slot_indices or not fitting_rooms):
            diagnostics.append(
                f"Exam '{exam.code}' ({exam.course_name}) has no legal (day, slot, room) "
                f"choice (required capacity {req_cap}). Check room capacities, allowed shifts, "
                "and invigilator availability."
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
    sec_day_vars: dict[tuple[str, int], list[cp_model.IntVar]],
) -> list[object]:
    """Add hard min_rest_days constraints and return soft spacing objective terms."""
    day_positions = exam_day_positions(days)
    min_rest = max(0, int(data.settings.min_rest_days))
    all_sec_keys = sorted(
        {normalize_key(s.code) for s in data.sections.values()}
        | {sk for sk, _d in sec_day_vars}
    )
    time_terms: list[object] = []
    for sec_k in all_sec_keys:
        day_flags: dict[int, cp_model.IntVar] = {}
        for d_idx in range(len(days)):
            bucket = sec_day_vars.get((sec_k, d_idx))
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
                if min_rest > 0:
                    if rest < min_rest:
                        if data.settings.min_rest_days_hard:
                            model.Add(day_flags[d1] + day_flags[d2] <= 1)
                        else:
                            both = model.NewBoolVar(f"rest_{sec_k}_{d1}_{d2}")
                            model.Add(both >= day_flags[d1] + day_flags[d2] - 1)
                            time_terms.append(25 * (min_rest - rest) * both)
                elif gap == 1:
                    both = model.NewBoolVar(f"consec_{sec_k}_{d1}_{d2}")
                    model.Add(both >= day_flags[d1] + day_flags[d2] - 1)
                    time_terms.append(25 * both)
    return time_terms


def _add_slot_balance_terms(
    model: cp_model.CpModel,
    data: ExamImportData,
    days: tuple[str, ...],
    slots: tuple[ExamSlot, ...],
    time_vars: list[dict[tuple[int, int], cp_model.IntVar]],
) -> list[object]:
    """Return soft objective terms that balance exams across time slots overall and per day.

    Strictly soft: never modifies hard constraints, pinned slots, or ``allowed_slot_codes``.
    Active only when ``len(slots) >= 2`` and ``data.settings.w_exam_slot_balance > 0``.
    """
    w_bal = int(getattr(data.settings, "w_exam_slot_balance", 0))
    if w_bal <= 0 or len(slots) < 2 or not data.exams:
        return []

    n_exams = len(data.exams)
    n_slots = len(slots)
    terms: list[object] = []

    # 1. Overall slot count imbalance + tiny +1 tie-breaker per later slot index
    #    so odd counts lean slightly toward earlier/Morning slots (s_idx = 0).
    slot_buckets: list[list[cp_model.IntVar]] = [[] for _ in range(n_slots)]
    day_slot_buckets: list[list[list[cp_model.IntVar]]] = [
        [[] for _ in range(n_slots)] for _ in range(len(days))
    ]
    for t_map in time_vars:
        for (d_idx, s_idx), tv in t_map.items():
            slot_buckets[s_idx].append(tv)
            day_slot_buckets[d_idx][s_idx].append(tv)

    slot_totals: list[cp_model.IntVar] = []
    for s_idx, bucket in enumerate(slot_buckets):
        sv = model.NewIntVar(0, len(bucket), f"slot_tot_{s_idx}")
        model.Add(sv == (sum(bucket) if bucket else 0))
        slot_totals.append(sv)
        if s_idx > 0 and bucket:
            terms.append(s_idx * sv)

    max_slot = model.NewIntVar(0, n_exams, "slot_tot_max")
    min_slot = model.NewIntVar(0, n_exams, "slot_tot_min")
    model.AddMaxEquality(max_slot, slot_totals)
    model.AddMinEquality(min_slot, slot_totals)
    terms.append(w_bal * (max_slot - min_slot))

    # 2. Per-day slot count imbalance so every exam day spreads across Morning & Afternoon.
    day_weight = max(1, w_bal // 2)
    for d_idx, per_slot in enumerate(day_slot_buckets):
        day_cap = max((len(b) for b in per_slot), default=0)
        if day_cap == 0:
            continue
        d_vars: list[cp_model.IntVar] = []
        for s_idx, bucket in enumerate(per_slot):
            dv = model.NewIntVar(0, len(bucket), f"dslot_{d_idx}_{s_idx}")
            model.Add(dv == (sum(bucket) if bucket else 0))
            d_vars.append(dv)
        d_max = model.NewIntVar(0, day_cap, f"dslot_max_{d_idx}")
        d_min = model.NewIntVar(0, day_cap, f"dslot_min_{d_idx}")
        model.AddMaxEquality(d_max, d_vars)
        model.AddMinEquality(d_min, d_vars)
        terms.append(day_weight * (d_max - d_min))

    return terms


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
    exam_days = tuple(data.settings.exam_days)
    slots = tuple(data.slots)
    if not exam_days or not slots:
        return ()

    room_ext, invig_ext = _index_exam_external_bookings(data)
    notes: list[str] = []

    # Externally contested halls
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

    # Externally contested invigilators referenced by exams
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
    days = data.settings.exam_days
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

    # Soft objective: room stability per section (prefer ONE room across all exams)
    terms: list[object] = []
    w_room = int(data.settings.w_exam_room_stability)
    if w_room > 0:
        for sec_k in sorted(sec_exam_indices):
            e_indices = sec_exam_indices[sec_k]
            if len(e_indices) < 2:
                continue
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

    days = data.settings.exam_days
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
    sec_day_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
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
                    sec_day_vars[(normalize_key(sec), d_idx)].append(tv)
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
    for bucket in sec_day_vars.values():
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

    # 5. Combined objective: rest-day spacing + slot balance + room stability
    obj_terms = _add_spacing_terms(model, data, days, sec_day_vars)
    obj_terms.extend(_add_slot_balance_terms(model, data, days, slots, time_vars))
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
            (_INFEASIBLE_MSG, *_exam_external_blocker_diagnostics(data)),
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

    days = data.settings.exam_days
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
    sec_day_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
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
                    sec_day_vars[(normalize_key(sec), d_idx)].append(tv)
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
    for bucket in sec_day_vars.values():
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
                    # Necessary bound: count rooms available in at least one slot of the clique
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

    # 5. Calendar-aware rest-day spacing, soft slot balance & optional hard min_rest_days
    time_terms = _add_spacing_terms(model, data, days, sec_day_vars)
    time_terms.extend(_add_slot_balance_terms(model, data, days, slots, time_vars))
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
            (_INFEASIBLE_MSG, *_exam_external_blocker_diagnostics(data)),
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

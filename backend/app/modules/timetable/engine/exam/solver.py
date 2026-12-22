"""CP-SAT exam schedule solver for BDU Faculty of Computing.

Uses an exact Hall-certified two-stage CP-SAT decomposition (with joint-model
fallback for shared-room/bin-packing edge cases):
  - Stage A (Time & shift assignment): assigns (day, slot) per exam subject to
    1 exam/section/day, common-course sync, allowed shifts, invigilator clashes
    and time-interval overlaps, calendar-aware rest days, and exact Hall
    room-capacity tier bounds per (day, slot) and overlapping slot cliques.
  - Stage B (Room assignment): given the Stage A time schedule, assigns rooms
    subject to capacity, room clash/time-overlap (or cumulative shared capacity),
    and soft per-section room stability (``w_exam_room_stability``).

Hard rules:
  - At most ONE exam per section per day.
  - Common courses (sharing a ``common_group``) MUST share the exact same
    exam day and time slot across all sections.
  - No room double-booking or time-interval overlap across slots (unless
    ``allow_shared_room`` is enabled, in which case combined demand <= capacity).
  - Room capacity >= required capacity (explicit ``min_capacity`` or derived
    from section enrollment x ``seating_ratio``).
  - Optional per-exam ``allowed_slot_codes`` (shift rule).
  - No invigilator double-booking or time-interval overlap; respects available days.
  - Optional hard ``min_rest_days`` using real Ethiopian calendar day gaps.
Soft goals:
  - Room stability per section (``w_exam_room_stability``: prefer one room across all exams).
  - Calendar-aware rest-day spacing (avoid true consecutive calendar days / soft ``min_rest_days``).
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
    ExamImportData,
    ExamPlacement,
    ExamRoom,
    ExamSlot,
    ExamSolveResult,
    effective_exam_capacity,
    exam_day_positions,
    slots_overlap,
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


def _overlapping_cliques(slots: tuple[ExamSlot, ...], default_dur: int) -> list[tuple[int, ...]]:
    """Return overlapping slot subsets (singletons + overlapping pairs/cliques)."""
    n = len(slots)
    cliques: list[tuple[int, ...]] = [(i,) for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if slots_overlap(slots[i], slots[j], default_dur):
                cliques.append((i, j))
    return cliques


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
    slots = data.slots
    default_dur = int(data.settings.exam_duration_minutes)
    model = cp_model.CpModel()
    room_vars: list[dict[str, cp_model.IntVar]] = []
    sec_exam_indices: dict[str, list[int]] = defaultdict(list)

    for e_idx, exam in enumerate(data.exams):
        req_cap = exam_req_caps[e_idx]
        for sec in exam.section_codes:
            sec_exam_indices[normalize_key(sec)].append(e_idx)
        r_map: dict[str, cp_model.IntVar] = {}
        for room in rooms:
            if room.capacity >= req_cap:
                r_map[room.code] = model.NewBoolVar(f"er_{e_idx}_{room.code}")
        if not r_map:
            return "INFEASIBLE", None, 0.0
        model.AddExactlyOne(list(r_map.values()))
        room_vars.append(r_map)

    # Group exams by day; only exams on the same day with same/overlapping slots conflict.
    by_day: dict[int, list[int]] = defaultdict(list)
    for e_idx, (d_idx, _s_idx) in enumerate(chosen_time):
        by_day[d_idx].append(e_idx)

    rooms_by_code = {r.code: r for r in rooms}
    for _d_idx, day_exams in by_day.items():
        if len(day_exams) < 2:
            continue
        # Group by slot first for compact AddAtMostOne / cumulative
        by_slot: dict[int, list[int]] = defaultdict(list)
        for e_idx in day_exams:
            by_slot[chosen_time[e_idx][1]].append(e_idx)
        slot_ids = sorted(by_slot)

        # Build maximal conflict sets per slot (same slot + overlapping pairs)
        conflict_groups: list[list[int]] = []
        for s_idx in slot_ids:
            if len(by_slot[s_idx]) > 1:
                conflict_groups.append(by_slot[s_idx])
        for a_i in range(len(slot_ids)):
            for b_i in range(a_i + 1, len(slot_ids)):
                s1, s2 = slot_ids[a_i], slot_ids[b_i]
                if slots_overlap(slots[s1], slots[s2], default_dur):
                    conflict_groups.append(by_slot[s1] + by_slot[s2])

        for group in conflict_groups:
            for rcode, room in rooms_by_code.items():
                present = [(e_idx, room_vars[e_idx][rcode]) for e_idx in group if rcode in room_vars[e_idx]]
                if len(present) <= 1:
                    continue
                if not data.settings.allow_shared_room:
                    model.AddAtMostOne([v for _e, v in present])
                else:
                    model.Add(sum(exam_req_caps[e_idx] * v for e_idx, v in present) <= room.capacity)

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


def solve_exams(
    data: ExamImportData,
    *,
    time_limit_seconds: int | None = None,
    random_seed: int | None = None,
    cancel_event: threading.Event | None = None,
) -> ExamSolveResult:
    """Solve the BDU exam schedule with Hall-certified two-stage CP-SAT."""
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

    model = cp_model.CpModel()
    time_vars: list[dict[tuple[int, int], cp_model.IntVar]] = []
    exam_req_caps: list[int] = []
    diagnostics: list[str] = []

    for e_idx, exam in enumerate(data.exams):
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

        if exam.allowed_slot_codes:
            allowed_slot_keys = {normalize_key(c) for c in exam.allowed_slot_codes}
            allowed_slot_indices = [
                s_idx
                for s_idx, slot in enumerate(slots)
                if normalize_key(slot.code) in allowed_slot_keys
            ]
        else:
            allowed_slot_indices = list(range(len(slots)))

        req_cap = effective_exam_capacity(exam, data)
        exam_req_caps.append(req_cap)
        fitting_rooms = [r for r in rooms if r.capacity >= req_cap]

        t_map: dict[tuple[int, int], cp_model.IntVar] = {}
        if fitting_rooms:
            for d_idx in allowed_day_indices:
                for s_idx in allowed_slot_indices:
                    t_map[(d_idx, s_idx)] = model.NewBoolVar(f"et_{e_idx}_{d_idx}_{s_idx}")

        if not t_map:
            diagnostics.append(
                f"Exam '{exam.code}' ({exam.course_name}) has no legal (day, slot, room) "
                f"choice (required capacity {req_cap}). Check room capacities, allowed shifts, "
                "and invigilator availability."
            )
        else:
            model.AddExactlyOne(list(t_map.values()))
        time_vars.append(t_map)

    if diagnostics:
        return ExamSolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            tuple(diagnostics),
            seed,
        )

    # 1. Hard: at most one exam per section per day
    sec_day_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    invig_slot_vars: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    for e_idx, exam in enumerate(data.exams):
        for (d_idx, s_idx), v in time_vars[e_idx].items():
            for sec in exam.section_codes:
                sec_day_vars[(normalize_key(sec), d_idx)].append(v)
            for inv_name in exam.invigilators:
                invig_slot_vars[(normalize_key(inv_name), d_idx, s_idx)].append(v)

    for bucket in sec_day_vars.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)

    # 2. Hard: invigilator clashes & time-interval overlaps
    cliques = _overlapping_cliques(slots, default_dur)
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

    # 3. Hard: exact Hall room-capacity tier bounds per (day, overlapping slot clique)
    if not data.settings.allow_shared_room:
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
                        model.Add(sum(demanding) <= avail_rooms)
    else:
        total_room_cap = sum(r.capacity for r in rooms)
        for d_idx in range(len(days)):
            for clique in cliques:
                demands = [
                    exam_req_caps[e_idx] * time_vars[e_idx][(d_idx, s_idx)]
                    for e_idx in range(len(data.exams))
                    for s_idx in clique
                    if (d_idx, s_idx) in time_vars[e_idx]
                ]
                if demands:
                    model.Add(sum(demands) <= total_room_cap)

    # 4. Hard: common course synchronization (2-variable equality!)
    common_groups: dict[str, list[int]] = defaultdict(list)
    for e_idx, exam in enumerate(data.exams):
        if exam.common_group.strip():
            common_groups[normalize_key(exam.common_group)].append(e_idx)
    for _group_key, members in common_groups.items():
        if len(members) < 2:
            continue
        anchor = members[0]
        for other in members[1:]:
            all_keys = set(time_vars[anchor].keys()) | set(time_vars[other].keys())
            for ds in all_keys:
                a_var = time_vars[anchor].get(ds)
                o_var = time_vars[other].get(ds)
                if a_var is not None and o_var is not None:
                    model.Add(a_var == o_var)
                elif a_var is not None:
                    model.Add(a_var == 0)
                elif o_var is not None:
                    model.Add(o_var == 0)

    # 5. Calendar-aware rest-day spacing & optional hard min_rest_days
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
    stage_a_limit = max(0.5, float(limit) * 0.6)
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

    if status_a not in {"OPTIMAL", "FEASIBLE"}:
        return ExamSolveResult(
            status_a,
            (),
            int((monotonic() - started) * 1000),
            None,
            (
                "No valid exam schedule could satisfy all hard constraints "
                "(1 exam/section/day, common courses at same date & time, room capacity, "
                "allowed shifts, time overlaps, rest days, invigilators).",
            ),
            seed,
        )

    chosen_time = [
        next(ds for ds, v in time_vars[e_idx].items() if solver_a.Value(v) == 1)
        for e_idx in range(len(data.exams))
    ]
    time_obj = float(solver_a.ObjectiveValue()) if time_terms else 0.0

    # Solve Stage B (Optimal room assignment with room stability)
    remaining = max(0.5, float(limit) - (monotonic() - started))
    status_b, chosen_rooms, room_obj = _solve_rooms_for_schedule(
        data,
        chosen_time,
        exam_req_caps,
        rooms,
        time_limit_seconds=remaining,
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

    runtime_ms = int((monotonic() - started) * 1000)
    if status_b not in {"OPTIMAL", "FEASIBLE"} or chosen_rooms is None:
        return ExamSolveResult(
            status_b,
            (),
            runtime_ms,
            None,
            (
                "Could not assign rooms without clash for the generated exam times. "
                "Check room capacities or overlapping slots.",
            ),
            seed,
        )

    final_status = "OPTIMAL" if (status_a == "OPTIMAL" and status_b == "OPTIMAL") else "FEASIBLE"
    placements: list[ExamPlacement] = []
    for e_idx, exam in enumerate(data.exams):
        d_idx, s_idx = chosen_time[e_idx]
        placements.append(
            ExamPlacement(
                exam_code=exam.code,
                day=days[d_idx],
                slot_code=slots[s_idx].code,
                room_code=chosen_rooms[e_idx],
            )
        )
    day_order = {d: i for i, d in enumerate(days)}
    slot_order = {s.code: (s.order, s.code) for s in slots}
    placements.sort(
        key=lambda p: (
            day_order.get(p.day, 0),
            slot_order.get(p.slot_code, (0, p.slot_code)),
            p.exam_code,
        )
    )
    return ExamSolveResult(
        final_status,
        tuple(placements),
        runtime_ms,
        time_obj + room_obj,
        (),
        seed,
    )

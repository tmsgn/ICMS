"""CP-SAT exam schedule solver for BDU Faculty of Computing.

Hard rules:
  - At most ONE exam per section per day.
  - Common courses (sharing a ``common_group``) MUST share the exact same
    exam day and time slot across all sections.
  - No room double-booking; room capacity >= required capacity.
  - No invigilator double-booking; respects invigilator available days.
Soft goals:
  - Prefer morning slots and avoid consecutive exam days for the same section.
"""

from __future__ import annotations

from collections import defaultdict
import threading
from time import monotonic

from ortools.sat.python import cp_model

from ..keys import normalize_key
from ..seeding import draw_seed
from .models import ExamImportData, ExamPlacement, ExamSolveResult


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


def solve_exams(
    data: ExamImportData,
    *,
    time_limit_seconds: int | None = None,
    random_seed: int | None = None,
    cancel_event: threading.Event | None = None,
) -> ExamSolveResult:
    """Solve the BDU exam schedule with CP-SAT."""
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

    model = cp_model.CpModel()
    exam_vars: list[list[tuple[int, int, str, cp_model.IntVar]]] = []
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
        fitting_rooms = [r for r in rooms if r.capacity >= exam.min_capacity]
        choices: list[tuple[int, int, str, cp_model.IntVar]] = []
        for d_idx in allowed_day_indices:
            for s_idx, _slot in enumerate(slots):
                for room in fitting_rooms:
                    var = model.NewBoolVar(f"ex_{e_idx}_{d_idx}_{s_idx}_{room.code}")
                    choices.append((d_idx, s_idx, room.code, var))
        if not choices:
            diagnostics.append(
                f"Exam '{exam.code}' ({exam.course_name}) has no legal (day, slot, room) "
                "choice. Check room capacities and invigilator availability."
            )
        else:
            model.AddExactlyOne([v for _d, _s, _r, v in choices])
        exam_vars.append(choices)

    if diagnostics:
        return ExamSolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            tuple(diagnostics),
            seed,
        )

    sec_day_vars: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    room_slot_vars: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    invig_slot_vars: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    exam_day_slot_vars: dict[tuple[int, int, int], list[cp_model.IntVar]] = defaultdict(list)

    for e_idx, (exam, choices) in enumerate(zip(data.exams, exam_vars, strict=True)):
        for d_idx, s_idx, room_code, var in choices:
            for sec in exam.section_codes:
                sec_day_vars[(normalize_key(sec), d_idx)].append(var)
            room_slot_vars[(normalize_key(room_code), d_idx, s_idx)].append(var)
            for inv_name in exam.invigilators:
                invig_slot_vars[(normalize_key(inv_name), d_idx, s_idx)].append(var)
            exam_day_slot_vars[(e_idx, d_idx, s_idx)].append(var)

    for bucket in sec_day_vars.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)
    for bucket in room_slot_vars.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)
    for bucket in invig_slot_vars.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)

    common_groups: dict[str, list[int]] = defaultdict(list)
    for e_idx, exam in enumerate(data.exams):
        if exam.common_group.strip():
            common_groups[normalize_key(exam.common_group)].append(e_idx)
    for _group_key, members in common_groups.items():
        if len(members) < 2:
            continue
        anchor = members[0]
        for other in members[1:]:
            for d_idx in range(len(days)):
                for s_idx in range(len(slots)):
                    a_sum = sum(exam_day_slot_vars.get((anchor, d_idx, s_idx), ()))
                    o_sum = sum(exam_day_slot_vars.get((other, d_idx, s_idx), ()))
                    model.Add(a_sum == o_sum)

    terms: list[object] = []
    for choices in exam_vars:
        for _d_idx, s_idx, _r, var in choices:
            if s_idx > 0:
                terms.append(10 * s_idx * var)

    for sec_k in {normalize_key(s.code) for s in data.sections.values()}:
        day_flags: dict[int, cp_model.IntVar] = {}
        for d_idx in range(len(days)):
            bucket = sec_day_vars.get((sec_k, d_idx))
            if bucket:
                flag = model.NewBoolVar(f"secday_{sec_k}_{d_idx}")
                model.AddMaxEquality(flag, bucket)
                day_flags[d_idx] = flag
        for d_idx in range(len(days) - 1):
            if d_idx in day_flags and (d_idx + 1) in day_flags:
                both = model.NewBoolVar(f"consec_{sec_k}_{d_idx}")
                model.Add(both >= day_flags[d_idx] + day_flags[d_idx + 1] - 1)
                terms.append(25 * both)

    if terms:
        model.Minimize(sum(terms))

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
    solver.parameters.max_time_in_seconds = float(limit)
    solver.parameters.random_seed = seed
    status_code = _solve_exam_with_cancel(solver, model, cancel_event)
    status = solver.StatusName(status_code)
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

    if status not in {"OPTIMAL", "FEASIBLE"}:
        return ExamSolveResult(
            status,
            (),
            runtime_ms,
            None,
            (
                "No valid exam schedule could satisfy all hard constraints "
                "(1 exam/section/day, common courses at same date & time, room capacity, invigilators).",
            ),
            seed,
        )

    placements: list[ExamPlacement] = []
    for exam, choices in zip(data.exams, exam_vars, strict=True):
        chosen = [(d, s, r) for d, s, r, v in choices if solver.Value(v) == 1]
        d_idx, s_idx, room_code = chosen[0]
        placements.append(
            ExamPlacement(
                exam_code=exam.code,
                day=days[d_idx],
                slot_code=slots[s_idx].code,
                room_code=room_code,
            )
        )
    day_order = {d: i for i, d in enumerate(days)}
    slot_order = {s.code: s.order for s in slots}
    placements.sort(
        key=lambda p: (day_order.get(p.day, 0), slot_order.get(p.slot_code, 0), p.exam_code)
    )
    return ExamSolveResult(
        status,
        tuple(placements),
        runtime_ms,
        float(solver.ObjectiveValue()) if terms else 0.0,
        (),
        seed,
    )

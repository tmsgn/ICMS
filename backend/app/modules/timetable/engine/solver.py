"""CP-SAT solver for one template week, built from the Stage 2 dataclasses.

The model is a port of the old app's choice model: one Boolean variable per
(occurrence, day, start block, room), one choice per occurrence, and
at-most-one occupancy per resource/day/block. There is no database.
"""

from __future__ import annotations

import os
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from time import monotonic
import random

from ortools.sat.python import cp_model

from .keys import normalize_key
from .models import ImportData, Placement, Session
from .rules import (
    booked_teachers,
    day_name,
    group_capacity,
    half_of_block,
    is_lab_session,
    lab_block_key,
    occupied_group_keys,
    paired_lab_keys,
    pair_key,
    parallel_lab_key,
    room_fits,
    section_reserved_overlaps,
    teacher_allows,
    window_band_ok,
    window_starts,
)

TWO_PHASE_FEASIBILITY_SHARE = 0.6
MAX_PHASE_ONE_SECONDS = 60.0
MAX_WORKERS = 8

# Soft weights. Gap penalty is 10; room-stability weights keep sections in their
# home_room and consolidate overflow while remaining soft.
GAP_WEIGHT = 10
W_HOME = 120
W_EXTRA_ROOM = 80
W_ROOM_SWITCH = 60
W_DAY_LENGTH = 1
W_AFTERNOON = 20
W_START = 8


@dataclass(frozen=True)
class SolveOptions:
    time_limit_seconds: int
    # None = draw a new random seed; default 1 keeps reproducible generation
    random_seed: int | None = 1
    cancel_event: threading.Event | None = None


@dataclass(frozen=True)
class SolveResult:
    status: str  # OPTIMAL / FEASIBLE / INFEASIBLE / UNKNOWN / MODEL_INVALID / CANCELLED
    placements: tuple[Placement, ...]
    runtime_ms: int
    objective_value: float | None
    diagnostics: tuple[str, ...]
    model_stats: dict[str, int]
    first_solution_ms: int | None = None
    cancelled: bool = False
    # Stage 8: CP-SAT best objective bound + gap percent (reported esp. when FEASIBLE)
    objective_bound: float | None = None
    objective_gap_percent: float | None = None
    # Raw CP-SAT status; Stage 14 always displays this status, never a label.
    display_status: str = ""
    # Debug only: CP-SAT status and wall time of each solve phase.
    phase_status: dict[str, str] = field(default_factory=dict)
    phase_timings_ms: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.display_status:
            object.__setattr__(self, "display_status", self.status)


@dataclass(frozen=True)
class _Choice:
    day: int
    start_index: int
    end_index: int
    start: int
    end: int
    room_code: str


@dataclass(frozen=True)
class _Task:
    session: Session
    occurrence: int
    choices: tuple[_Choice, ...]


def _worker_count() -> int:
    return max(1, min(MAX_WORKERS, os.cpu_count() or 1))


def _solve_with_cancel(
    solver: cp_model.CpSolver,
    model: cp_model.CpModel,
    cancel_event: threading.Event | None,
    callback: cp_model.CpSolverSolutionCallback | None = None,
) -> int:
    """Run CP-SAT while a watchdog calls StopSearch() on cancellation."""
    if cancel_event is None:
        return solver.Solve(model, callback) if callback is not None else solver.Solve(model)
    if cancel_event.is_set():
        return cp_model.UNKNOWN

    done = threading.Event()

    def watch() -> None:
        while not done.wait(0.1):
            if cancel_event.is_set():
                solver.StopSearch()
                return

    watcher = threading.Thread(target=watch, name="cp-sat-cancel", daemon=True)
    watcher.start()
    try:
        return solver.Solve(model, callback) if callback is not None else solver.Solve(model)
    finally:
        done.set()
        watcher.join(timeout=1.0)


def _cancelled_result(
    started: float,
    model_stats: dict[str, int],
    first_solution_ms: int | None = None,
) -> SolveResult:
    return SolveResult(
        "CANCELLED",
        (),
        int((monotonic() - started) * 1000),
        None,
        ("Generation was cancelled.",),
        model_stats,
        first_solution_ms=first_solution_ms,
        cancelled=True,
    )


def _new_solver(
    seconds: float,
    *,
    stop_after_first_solution: bool = False,
    random_seed: int = 1,
):
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.1, seconds)
    solver.parameters.num_search_workers = _worker_count()
    solver.parameters.random_seed = int(random_seed)
    solver.parameters.stop_after_first_solution = stop_after_first_solution
    return solver


def _status_name(solver: cp_model.CpSolver, status: int) -> str:
    name = solver.StatusName(status)
    return "MODEL_INVALID" if name == "MODEL_INVALID" else name


def _required_teacher_minutes(data: ImportData) -> dict[str, int]:
    required: dict[str, int] = defaultdict(int)
    for session in data.sessions:
        for teacher in booked_teachers(session):
            required[teacher] += session.duration_minutes * session.weekly_frequency
    return required


def _required_group_periods(data: ImportData) -> dict[str, int]:
    required: dict[str, int] = defaultdict(int)
    for session in data.sessions:
        for group in occupied_group_keys(session):
            required[group] += session.weekly_periods
    return required


def _starts_for(data: ImportData, session) -> list[int]:
    starts = window_starts(data.time_blocks, session.consecutive_periods)
    if data.settings.band_mode:
        starts = [
            index
            for index in starts
            if window_band_ok(
                data.time_blocks,
                index,
                session.consecutive_periods,
                data.settings,
            )
        ]
    return starts


def _preflight(data: ImportData) -> list[str]:
    """Necessary conditions that make a schedule impossible, with plain reasons."""
    diagnostics: list[str] = []
    for session in data.sessions:
        if not _starts_for(data, session):
            diagnostics.append(
                f"Session '{session.code}' needs {session.consecutive_periods} "
                "back-to-back teaching periods, but no such window exists without "
                "crossing lunch."
            )
        if not any(room_fits(room, session) for room in data.rooms.values()):
            diagnostics.append(
                f"No room fits session '{session.code}' "
                f"(capacity {session.min_capacity}, type "
                f"'{session.required_room_type}', features "
                f"{', '.join(session.required_features) or 'none'})."
            )

    required_teacher = _required_teacher_minutes(data)
    for name, minutes in required_teacher.items():
        teacher = data.teachers.get(normalize_key(name))
        if teacher is None:
            continue
        if (
            teacher.max_minutes_per_week is not None
            and minutes > teacher.max_minutes_per_week
        ):
            diagnostics.append(
                f"Teacher '{teacher.name}' is assigned {minutes} minutes per week "
                f"but max_minutes_per_week is {teacher.max_minutes_per_week}."
            )
    for session in data.sessions:
        for name in booked_teachers(session):
            teacher = data.teachers.get(normalize_key(name))
            if (
                teacher is not None
                and teacher.max_minutes_per_day is not None
                and session.duration_minutes > teacher.max_minutes_per_day
            ):
                diagnostics.append(
                    f"Session '{session.code}' lasts {session.duration_minutes} "
                    f"minutes but teacher '{teacher.name}' has "
                    f"max_minutes_per_day {teacher.max_minutes_per_day}."
                )

    capacity = group_capacity(data.time_blocks, len(data.settings.working_days))
    for group, periods in _required_group_periods(data).items():
        if periods > capacity:
            diagnostics.append(
                f"Group '{group}' needs {periods} periods this week but only "
                f"{capacity} teaching periods exist."
            )
    diagnostics.extend(_lab_capacity_diagnostics(data))
    return diagnostics


def _lab_capacity_diagnostics(data: ImportData) -> list[str]:
    """Stage 12 preflight for one_lab_per_half_day."""
    if not getattr(data.settings, "one_lab_per_half_day", True):
        return []
    from .rules import section_lab_block_counts, total_half_days

    notes: list[str] = []
    total = total_half_days(data)
    for section_key, count in sorted(section_lab_block_counts(data).items()):
        section = data.sections.get(section_key)
        if section is None or count <= total:
            continue
        notes.append(
            f"Section '{section.code}' has {count} lab blocks but only "
            f"{total} half-days are available ({len(data.settings.working_days)} "
            "working day(s) x 2); one_lab_per_half_day cannot be satisfied."
        )
    return notes


def _teacher_allows(
    data: ImportData, name: str, day: int, start: int, end: int
) -> bool:
    teacher = data.teachers.get(_teacher_key(data, name))
    return teacher is not None and teacher_allows(teacher, day, start, end)


def _index_external_bookings(data: ImportData):
    room_ext: dict[tuple[str, int], list[object]] = defaultdict(list)
    teacher_ext: dict[tuple[str, int], list[object]] = defaultdict(list)
    for b in getattr(data, "external_bookings", ()):
        key = (normalize_key(b.resource_key), int(b.day))
        if b.resource_kind == "room":
            room_ext[key].append(b)
        elif b.resource_kind == "teacher":
            teacher_ext[key].append(b)
    return room_ext, teacher_ext


def _build_tasks(data: ImportData) -> tuple[list[_Task], list[str]]:
    tasks: list[_Task] = []
    diagnostics: list[str] = []
    blocks = data.time_blocks
    has_ext = bool(getattr(data, "external_bookings", ()))
    room_ext, teacher_ext = _index_external_bookings(data) if has_ext else ({}, {})
    for session in data.sessions:
        starts = _starts_for(data, session)
        active_teachers = booked_teachers(session)
        session_sections = [
            data.sections[normalize_key(sc)]
            for sc in session.section_codes
            if normalize_key(sc) in data.sections
        ]
        for occurrence in range(session.weekly_frequency):
            choices: list[_Choice] = []
            ext_holders: set[str] = set()
            ext_blocked_rooms: set[str] = set()
            ext_blocked_teachers: set[str] = set()
            reserved_blocked = 0
            for day in data.settings.working_days:
                for start_index in starts:
                    start = blocks[start_index].start
                    end = start + session.duration_minutes
                    last_block = blocks[start_index + session.consecutive_periods - 1]
                    if end > last_block.end:
                        continue
                    if any(
                        section_reserved_overlaps(sec, day, start, end)
                        for sec in session_sections
                    ):
                        reserved_blocked += 1
                        continue
                    if not all(
                        _teacher_allows(
                            data, name, day, start, end
                        )
                        for name in active_teachers
                    ):
                        continue
                    if has_ext:
                        t_blocked = False
                        for name in active_teachers:
                            for b in teacher_ext.get((normalize_key(name), day), ()):
                                if start < b.end and b.start < end:
                                    t_blocked = True
                                    ext_holders.add(b.holder_faculty or _UNKNOWN_HOLDER)
                                    ext_blocked_teachers.add(name)
                                    break
                            if t_blocked:
                                break
                        if t_blocked:
                            continue
                    for room in data.rooms.values():
                        if room_fits(room, session):
                            if has_ext:
                                r_blocked = False
                                for b in room_ext.get((normalize_key(room.code), day), ()):
                                    if start < b.end and b.start < end:
                                        r_blocked = True
                                        ext_holders.add(b.holder_faculty or _UNKNOWN_HOLDER)
                                        ext_blocked_rooms.add(room.code)
                                        break
                                if r_blocked:
                                    continue
                            choices.append(
                                _Choice(
                                    day=day,
                                    start_index=start_index,
                                    end_index=start_index
                                    + session.consecutive_periods
                                    - 1,
                                    start=start,
                                    end=end,
                                    room_code=room.code,
                                )
                            )
            if not choices:
                detail_parts: list[str] = []
                if ext_blocked_rooms:
                    detail_parts.append(
                        f"room(s) {', '.join(sorted(ext_blocked_rooms))}"
                    )
                if ext_blocked_teachers:
                    detail_parts.append(
                        f"lecturer(s) {', '.join(sorted(ext_blocked_teachers))}"
                    )
                holder_note = (
                    f" External bookings on {' and '.join(detail_parts)} held by: {', '.join(sorted(ext_holders))}."
                    if ext_holders and detail_parts
                    else (
                        f" External bookings held by: {', '.join(sorted(ext_holders))}."
                        if ext_holders
                        else ""
                    )
                )
                reserved_note = (
                    f" {reserved_blocked} slot(s) blocked by section reserved slots."
                    if reserved_blocked
                    else ""
                )
                diagnostics.append(
                    f"Session '{session.code}' occurrence {occurrence + 1} has no "
                    "possible day/time/room. Check the teachers' available_days and "
                    "available_from/available_to, the room type/features, and the "
                    f"working-day hours.{holder_note}{reserved_note}"
                )
            tasks.append(_Task(session, occurrence, tuple(choices)))
    return tasks, diagnostics


def _teacher_key(data: ImportData, name: str) -> str:
    for key, teacher in data.teachers.items():
        if teacher.name == name:
            return key
    return name.casefold()


def _build_hard_model(
    data: ImportData, tasks: list[_Task]
) -> tuple[
    cp_model.CpModel,
    list[list[tuple[_Choice, cp_model.IntVar]]],
]:
    model = cp_model.CpModel()
    variables: list[list[tuple[_Choice, cp_model.IntVar]]] = []
    index = 0
    for task in tasks:
        entries = []
        for choice in task.choices:
            variable = model.NewBoolVar(f"place_{index}")
            index += 1
            entries.append((choice, variable))
        model.AddExactlyOne([variable for _choice, variable in entries])
        variables.append(entries)

    # Occurrences of one session must use different days.
    per_session_day: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    for task, entries in zip(tasks, variables, strict=True):
        for choice, variable in entries:
            per_session_day[(task.session.code, choice.day)].append(variable)
    for bucket in per_session_day.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)

    # Teacher, room and student-group occupancy.
    slots: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    for task, entries in zip(tasks, variables, strict=True):
        session = task.session
        active_teachers = booked_teachers(session)
        for choice, variable in entries:
            keys = [
                *(f"teacher:{_teacher_key(data, name)}" for name in active_teachers),
                f"room:{choice.room_code.casefold()}",
                *(f"group:{group.casefold()}" for group in occupied_group_keys(session)),
            ]
            for block_index in range(choice.start_index, choice.end_index + 1):
                for key in keys:
                    slots[(key, choice.day, block_index)].append(variable)
    for bucket in slots.values():
        if len(bucket) > 1:
            model.AddAtMostOne(bucket)

    # Teacher workload: every booked teacher counts, every occurrence counts once.
    teacher_day: dict[tuple[str, int], list[object]] = defaultdict(list)
    teacher_week: dict[str, list[object]] = defaultdict(list)
    for task, entries in zip(tasks, variables, strict=True):
        duration = task.session.duration_minutes
        active_teachers = booked_teachers(task.session)
        for choice, variable in entries:
            for name in active_teachers:
                key = _teacher_key(data, name)
                teacher_day[(key, choice.day)].append(duration * variable)
                teacher_week[key].append(duration * variable)
    for (key, _day), terms in teacher_day.items():
        teacher = data.teachers.get(key)
        if teacher is not None and teacher.max_minutes_per_day is not None:
            model.Add(sum(terms) <= teacher.max_minutes_per_day)
    for key, terms in teacher_week.items():
        teacher = data.teachers.get(key)
        if teacher is not None and teacher.max_minutes_per_week is not None:
            model.Add(sum(terms) <= teacher.max_minutes_per_week)

    _add_pair_constraints(model, data, tasks, variables)
    _add_parallel_lab_constraints(model, tasks, variables)
    _add_lab_mix_constraints(model, data, tasks, variables)
    return model, variables


def _add_pair_constraints(
    model: cp_model.CpModel,
    data: ImportData,
    tasks: list[_Task],
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
) -> None:
    """Stage 8 HARD constraints for sessions sharing a non-empty pair_key.

    For each pair: same day; same half-day; back-to-back with no gap (one ends
    exactly where the other starts, either order); never across lunch; SAME
    physical room. Band mode keeps each member band-aligned, which with
    back-to-back gives a 2-period band then a 3-period band, or the reverse.
    """
    blocks = data.time_blocks
    by_key: dict[str, list[int]] = defaultdict(list)
    for index, task in enumerate(tasks):
        key = pair_key(task.session)
        if key:
            by_key[key.casefold()].append(index)

    def compatible(left: _Choice, right: _Choice) -> bool:
        if left.day != right.day:
            return False
        if left.room_code.casefold() != right.room_code.casefold():
            return False
        if not (left.end == right.start or right.end == left.start):
            return False
        # same half-day (each member individually never crosses lunch)
        if half_of_block(blocks, left.start_index) != half_of_block(
            blocks, right.start_index
        ):
            return False
        return True

    for members in by_key.values():
        if len(members) != 2:
            continue  # importer rejects; stay safe
        a_index, b_index = members
        a_vars = [(choice, var) for choice, var in variables[a_index]]
        b_vars = [(choice, var) for choice, var in variables[b_index]]
        for choice_a, var_a in a_vars:
            for choice_b, var_b in b_vars:
                if not compatible(choice_a, choice_b):
                    model.Add(var_a + var_b <= 1)


def _add_parallel_lab_constraints(
    model: cp_model.CpModel,
    tasks: list[_Task],
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
) -> None:
    """HARD constraints for sessions sharing a non-empty ``parallel_lab_key``.

    All members must run at the exact same ``(day, start, end)`` (room clash
    prevents sharing a room, so G1 & G2 rotate in separate labs simultaneously).
    """
    by_key: dict[str, list[int]] = defaultdict(list)
    for index, task in enumerate(tasks):
        key = parallel_lab_key(task.session)
        if key:
            by_key[key.casefold()].append(index)

    for members in by_key.values():
        if len(members) < 2:
            continue
        slot_maps: list[dict[tuple[int, int, int], list[cp_model.IntVar]]] = []
        all_slots: set[tuple[int, int, int]] = set()
        for m_idx in members:
            by_slot: dict[tuple[int, int, int], list[cp_model.IntVar]] = defaultdict(list)
            for choice, var in variables[m_idx]:
                slot = (choice.day, choice.start, choice.end)
                by_slot[slot].append(var)
                all_slots.add(slot)
            slot_maps.append(by_slot)
        anchor = slot_maps[0]
        for other in slot_maps[1:]:
            for slot in sorted(all_slots):
                a_vars = anchor.get(slot, ())
                o_vars = other.get(slot, ())
                if a_vars and o_vars:
                    model.Add(sum(a_vars) == sum(o_vars))
                elif a_vars:
                    model.Add(sum(a_vars) == 0)
                elif o_vars:
                    model.Add(sum(o_vars) == 0)


def _add_lab_mix_constraints(
    model: cp_model.CpModel,
    data: ImportData,
    tasks: list[_Task],
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
) -> None:
    """HARD: at most one lab BLOCK per student group (G1 / G2) per day per half-day.

    - A whole-section lab occupies BOTH (section, G1) and (section, G2).
    - A G1-only lab occupies only (section, G1); a G2-only lab occupies only (section, G2).
    - Running Course A (G1) and Course B (G2) in the same half-day is valid.
    - A lab pair (same course, pair_key) is ONE block per group.
    """
    if not getattr(data.settings, "one_lab_per_half_day", True):
        return
    blocks = data.time_blocks
    paired = paired_lab_keys(data)
    section_keys = {normalize_key(code) for code in data.sections}
    # (section, group, day, half, block_key) -> choice variables contributing to block
    block_vars: dict[tuple[str, str, int, int, str], list[cp_model.IntVar]] = defaultdict(list)
    for task, entries in zip(tasks, variables, strict=True):
        session = task.session
        if not is_lab_session(session):
            continue
        block_key = lab_block_key(session, paired)
        section_codes = [normalize_key(code) for code in session.section_codes]
        groups = ("G1", "G2") if session.scope == "whole_section" else ((session.group or "G1").upper(),)
        for choice, variable in entries:
            half = half_of_block(blocks, choice.start_index)
            for section_key in section_codes:
                if section_key not in section_keys:
                    continue
                for grp in groups:
                    block_vars[(section_key, grp, choice.day, half, block_key)].append(variable)
    # (section, group, day, half) -> list of block-active flags
    by_slot: dict[tuple[str, str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    for slot, flags in block_vars.items():
        section_key, grp, day, half, _block_key = slot
        block_flag = model.NewBoolVar(
            f"labblock_{section_key}_{grp}_{day}_{half}_{len(by_slot)}"
        )
        model.AddMaxEquality(block_flag, flags)
        by_slot[(section_key, grp, day, half)].append(block_flag)
    for slot_flags in by_slot.values():
        if len(slot_flags) > 1:
            model.AddAtMostOne(slot_flags)


def _add_objective(
    model: cp_model.CpModel,
    data: ImportData,
    tasks: list[_Task],
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
) -> list[object]:
    """Soft goals, added only after a hard-feasible incumbent exists."""
    terms: list[object] = []
    # Stage 9: weights from Settings with Stage-8 defaults
    w_gap = getattr(data.settings, "w_gap", GAP_WEIGHT)
    w_day_length = getattr(data.settings, "w_day_length", W_DAY_LENGTH)
    w_afternoon = getattr(data.settings, "w_afternoon", W_AFTERNOON)
    w_start = getattr(data.settings, "w_start", W_START)
    teaching = [block for block in data.time_blocks if block.kind == "teaching"]
    position_by_block = {
        index: position
        for position, index in enumerate(
            block_index
            for block_index, block in enumerate(data.time_blocks)
            if block.kind == "teaching"
        )
    }
    if not teaching:
        return terms
    last_position = len(teaching) - 1

    # Group gaps and spread across days.
    group_slot: dict[tuple[str, int, int], list[cp_model.IntVar]] = defaultdict(list)
    group_day: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    for task, entries in zip(tasks, variables, strict=True):
        for choice, variable in entries:
            for group in occupied_group_keys(task.session):
                group_day[(group, choice.day)].append(variable)
                for block_index in range(choice.start_index, choice.end_index + 1):
                    group_slot[(group, choice.day, block_index)].append(variable)

    by_group_day: dict[tuple[str, int], dict[int, list[cp_model.IntVar]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for (group, day, block_index), bucket in group_slot.items():
        position = position_by_block.get(block_index)
        if position is not None:
            by_group_day[(group, day)][position].extend(bucket)

    for (group, day), per_position in by_group_day.items():
        occupied = []
        effective_first = []
        effective_last = []
        for position in sorted(per_position):
            bucket = per_position[position]
            flag = model.NewBoolVar(f"g_{group}_{day}_{position}")
            model.AddMaxEquality(flag, bucket)
            occupied.append(flag)
            first_value = model.NewIntVar(0, len(teaching), f"gf_{group}_{day}_{position}")
            last_value = model.NewIntVar(0, len(teaching), f"gl_{group}_{day}_{position}")
            model.Add(first_value == position).OnlyEnforceIf(flag)
            model.Add(first_value == len(teaching)).OnlyEnforceIf(flag.Not())
            model.Add(last_value == position).OnlyEnforceIf(flag)
            model.Add(last_value == 0).OnlyEnforceIf(flag.Not())
            effective_first.append(first_value)
            effective_last.append(last_value)
        if not occupied:
            continue
        present = model.NewBoolVar(f"gp_{group}_{day}")
        model.AddMaxEquality(present, occupied)
        first = model.NewIntVar(0, len(teaching), f"gfirst_{group}_{day}")
        last = model.NewIntVar(0, len(teaching), f"glast_{group}_{day}")
        model.AddMinEquality(first, effective_first)
        model.AddMaxEquality(last, effective_last)
        gap = model.NewIntVar(0, len(teaching), f"ggap_{group}_{day}")
        model.Add(gap == 0).OnlyEnforceIf(present.Not())
        model.Add(gap == last - first + 1 - sum(occupied)).OnlyEnforceIf(present)
        terms.append(w_gap * gap)
        # Stage 11 SOFT start-early: penalty w_start * L, where L = number of
        # teaching periods in this day before the group's first occupied period
        # (lunch not counted; afternoon-only days have L=5; empty days no cost).
        if w_start > 0:
            leading = model.NewIntVar(0, len(teaching), f"gleading_{group}_{day}")
            model.Add(leading == 0).OnlyEnforceIf(present.Not())
            model.Add(leading == first).OnlyEnforceIf(present)
            terms.append(w_start * leading)
        # Stage 8: small penalty for every period a group's day ends late
        # (day length); a day present ends at `last`, 0-based teaching index.
        late = model.NewIntVar(0, len(teaching), f"glate_{group}_{day}")
        model.Add(late == 0).OnlyEnforceIf(present.Not())
        model.Add(late == last).OnlyEnforceIf(present)
        terms.append(w_day_length * late)

    for group in sorted({group for group, _day in group_day}):
        used_days = []
        for day in data.settings.working_days:
            bucket = group_day.get((group, day))
            if not bucket:
                continue
            used = model.NewBoolVar(f"gd_{group}_{day}")
            model.AddMaxEquality(used, bucket)
            used_days.append(used)
        if used_days:
            terms.append(50 * (len(data.settings.working_days) - sum(used_days)))

    # Avoid very early and very late slots when an alternative exists.
    # Stage 8: REMOVED in band mode -- the real day starts in the first band;
    # replaced by the day-length (ends-late) penalty above + gap penalty.
    if not data.settings.band_mode:
        for task, entries in zip(tasks, variables, strict=True):
            for choice, variable in entries:
                start_position = position_by_block.get(choice.start_index)
                end_position = position_by_block.get(choice.end_index)
                if start_position == 0:
                    terms.append(3 * variable)
                if end_position == last_position:
                    terms.append(3 * variable)

    # Avoid more than six periods for one teacher in one day.
    teacher_day_periods: dict[tuple[str, int], list[object]] = defaultdict(list)
    teacher_day_possible: dict[tuple[str, int], int] = defaultdict(int)
    for task, entries in zip(tasks, variables, strict=True):
        periods = task.session.consecutive_periods
        days_for_task = {choice.day for choice, _variable in entries}
        for name in booked_teachers(task.session):
            key = _teacher_key(data, name)
            for day in days_for_task:
                teacher_day_possible[(key, day)] += periods
            for choice, variable in entries:
                teacher_day_periods[(key, choice.day)].append(periods * variable)
    for (key, day), period_terms in teacher_day_periods.items():
        possible = teacher_day_possible[(key, day)]
        if possible <= 6:
            continue
        over = model.NewIntVar(0, possible, f"tover_{key}_{day}")
        model.Add(over >= sum(period_terms) - 6)
        terms.append(20 * over)

    _add_afternoon_terms(model, data, tasks, variables, terms, w_afternoon)
    _add_home_room_terms(model, data, tasks, variables, terms)
    return terms


def _add_afternoon_terms(
    model: cp_model.CpModel,
    data: ImportData,
    tasks: list[_Task],
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
    terms: list[object],
    w_afternoon: int,
) -> None:
    """Stage 9 SOFT morning preference (optimisation phase only).

    Real BDU practice: students prefer mornings; after lunch a group normally
    has at most ONE lecture-type class per day. For every (group, day), let A =
    number of NON-LAB sessions of that group in the afternoon half-day (lecture,
    tutorial, lec_tut; a whole-section session counts for both groups; a
    combined session counts once per group). Penalty = W_AFTERNOON * max(0, A-1).
    Lab sessions and lab pairs are NOT counted. No day-balancing/afternoon-use
    term is added. Never makes a timetable infeasible.
    """
    if w_afternoon <= 0:
        return
    blocks = data.time_blocks
    afternoon: dict[tuple[str, int], list[cp_model.IntVar]] = defaultdict(list)
    for task, entries in zip(tasks, variables, strict=True):
        session = task.session
        if is_lab_session(session):
            continue
        groups = occupied_group_keys(session)
        for choice, variable in entries:
            # afternoon half-day = after-lunch half(s); half 0 = morning
            if half_of_block(blocks, choice.start_index) < 1:
                continue
            for group in groups:
                afternoon[(group, choice.day)].append(variable)
    for (group, day), flags in afternoon.items():
        if not flags:
            continue
        over = model.NewIntVar(0, len(flags), f"aft_{group}_{day}")
        model.Add(over >= sum(flags) - 1)
        model.Add(over >= 0)
        terms.append(w_afternoon * over)


def _add_home_room_terms(
    model: cp_model.CpModel,
    data: ImportData,
    tasks: list[_Task],
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
    terms: list[object],
) -> None:
    """Soft home-room & room-stability terms (optimisation phase only; never infeasible).

    Applies to single-section non-lab sessions (lecture, tutorial, lec_tut):
      - ``w_home_room``: per occurrence placed outside ``section.home_room`` (when set)
      - ``w_extra_room``: per distinct non-lab room beyond 1 used by the section in a week
      - ``w_room_switch``: per room switch between consecutive non-lab periods within a half-day
    """
    from .keys import normalize_key

    w_home = getattr(data.settings, "w_home_room", W_HOME)
    w_extra_room = getattr(data.settings, "w_extra_room", W_EXTRA_ROOM)
    w_room_switch = getattr(data.settings, "w_room_switch", W_ROOM_SWITCH)
    if w_home <= 0 and w_extra_room <= 0 and w_room_switch <= 0:
        return

    rooms = list(data.rooms.values())
    blocks = data.time_blocks
    relevant: dict[str, list[tuple[Session, list[tuple[_Choice, cp_model.IntVar]]]]] = (
        defaultdict(list)
    )
    for task, entries in zip(tasks, variables, strict=True):
        session = task.session
        if is_lab_session(session):
            continue
        if len(session.section_codes) != 1:
            continue  # exclude combined sessions
        key = normalize_key(session.section_codes[0])
        relevant[key].append((session, entries))

    sections = {normalize_key(code): section for code, section in data.sections.items()}
    for section_key in sorted(sections):
        section = sections[section_key]
        members = relevant.get(section_key, [])
        if not members:
            continue

        home_set = {r.casefold() for r in section.effective_home_rooms}
        # 1. Per-session penalty when placed outside all listed home_rooms
        if w_home > 0 and home_set:
            for _session, entries in members:
                for choice, variable in entries:
                    if choice.room_code.casefold() not in home_set:
                        terms.append(w_home * variable)

        # 2. Weekly extra lecture rooms beyond 1 per section
        if w_extra_room > 0:
            hosting: list[str] = []
            for room in rooms:
                if any(room_fits(room, session) for session, _entries in members):
                    hosting.append(room.code)
            if len(hosting) > 1:
                uses: list[cp_model.IntVar] = []
                for room_code in hosting:
                    room_key = room_code.casefold()
                    flag = model.NewBoolVar(f"uses_{section_key}_{room_key}")
                    any_task = False
                    for _session, entries in members:
                        task_feeders = [
                            variable
                            for choice, variable in entries
                            if choice.room_code.casefold() == room_key
                        ]
                        if task_feeders:
                            any_task = True
                            # Since exactly 1 choice per task is selected, sum(task_feeders) <= 1;
                            # bounding flag >= sum(task_feeders) is tighter in the LP relaxation than MaxEquality.
                            model.Add(sum(task_feeders) <= flag)
                    if not any_task:
                        model.Add(flag == 0)
                    uses.append(flag)
                terms.append(w_extra_room * (sum(uses) - 1))

        # 3. Consecutive mid-half-day room switch penalty
        if w_room_switch > 0 and len(members) >= 2:
            has_group_scope = any(session.scope != "whole_section" for session, _ in members)
            ends: dict[tuple[str, int, int, int], dict[str, list[cp_model.IntVar]]] = defaultdict(
                lambda: defaultdict(list)
            )
            starts: dict[tuple[str, int, int, int], dict[str, list[cp_model.IntVar]]] = defaultdict(
                lambda: defaultdict(list)
            )
            for session, entries in members:
                streams = (
                    tuple(g.casefold() for g in occupied_group_keys(session))
                    if has_group_scope
                    else (section_key,)
                )
                for choice, variable in entries:
                    half = half_of_block(blocks, choice.start_index)
                    room_key = choice.room_code.casefold()
                    for stream in streams:
                        ends[(stream, choice.day, half, choice.end)][room_key].append(variable)
                        starts[(stream, choice.day, half, choice.start)][room_key].append(variable)
            for key in sorted(set(ends) & set(starts)):
                ends_by_room = ends[key]
                starts_by_room = starts[key]
                if len(set(ends_by_room) | set(starts_by_room)) < 2:
                    continue
                stream, day, half, minute = key
                sw = model.NewBoolVar(f"rsw_{stream}_{day}_{half}_{minute}")
                for r_end, end_vars in ends_by_room.items():
                    other_starts = [
                        v
                        for r_start, vs in starts_by_room.items()
                        if r_start != r_end
                        for v in vs
                    ]
                    if other_starts:
                        model.Add(sw >= sum(end_vars) + sum(other_starts) - 1)
                terms.append(w_room_switch * sw)


def _extract(
    tasks: list[_Task],
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
    solver: cp_model.CpSolver,
) -> tuple[Placement, ...] | None:
    placements: list[Placement] = []
    for task, entries in zip(tasks, variables, strict=True):
        chosen = [
            choice for choice, variable in entries if solver.Value(variable) == 1
        ]
        if len(chosen) != 1:
            return None
        choice = chosen[0]
        placements.append(
            Placement(
                session_code=task.session.code,
                occurrence=task.occurrence,
                day=choice.day,
                start=choice.start,
                end=choice.end,
                room_code=choice.room_code,
            )
        )
    placements.sort(
        key=lambda item: (item.day, item.start, item.session_code, item.occurrence)
    )
    return tuple(placements)


def _gap_percent(objective: float | None, bound: float | None) -> float | None:
    if objective is None or bound is None:
        return None
    return abs(objective - bound) / max(abs(objective), 1e-9) * 100.0


# Fallback label when an external booking has no holder faculty name recorded.
_UNKNOWN_HOLDER = "another faculty"


def _external_blocker_diagnostics(data: ImportData) -> list[str]:
    """Explain which other faculties occupy shared rooms or lecturers on global INFEASIBLE."""
    ext_bookings = getattr(data, "external_bookings", ())
    if not ext_bookings:
        return []

    teaching = [
        (idx, blk) for idx, blk in enumerate(data.time_blocks) if blk.kind == "teaching"
    ]
    working_days = tuple(data.settings.working_days)
    if not teaching or not working_days:
        return []

    room_ext, teacher_ext = _index_external_bookings(data)
    notes: list[str] = []

    # 1. Room-type & individual shared room pressure from external bookings
    req_by_type: dict[str, int] = defaultdict(int)
    type_display: dict[str, str] = {}
    for session in data.sessions:
        tk = normalize_key(session.required_room_type)
        req_by_type[tk] += session.weekly_periods
        type_display.setdefault(tk, session.required_room_type)

    room_blocked_cells: dict[str, set[tuple[int, int]]] = {}
    room_holders: dict[str, dict[str, int]] = {}
    for r_key, room in data.rooms.items():
        blocked_cells: set[tuple[int, int]] = set()
        holder_counts: dict[str, int] = defaultdict(int)
        for day in working_days:
            bookings = room_ext.get((r_key, int(day)), ())
            if not bookings:
                continue
            for blk_idx, blk in teaching:
                holders_here = {
                    (b.holder_faculty or _UNKNOWN_HOLDER)
                    for b in bookings
                    if blk.start < b.end and b.start < blk.end
                }
                if holders_here:
                    blocked_cells.add((int(day), blk_idx))
                    for h in holders_here:
                        holder_counts[h] += 1
        if blocked_cells:
            room_blocked_cells[r_key] = blocked_cells
            room_holders[r_key] = dict(holder_counts)

    for rtype_key, req_periods in sorted(req_by_type.items(), key=lambda kv: kv[1], reverse=True):
        fitting_keys = [
            r_key
            for r_key, room in data.rooms.items()
            if rtype_key in {normalize_key(t) for t in room.effective_room_types}
        ]
        if not fitting_keys:
            continue
        total_cap = len(fitting_keys) * len(working_days) * len(teaching)
        blocked_total = 0
        type_holders: dict[str, int] = defaultdict(int)
        contested_rooms: list[str] = []
        for r_key in fitting_keys:
            b_cells = room_blocked_cells.get(r_key)
            if not b_cells:
                continue
            blocked_total += len(b_cells)
            contested_rooms.append(data.rooms[r_key].code)
            for h, cnt in room_holders.get(r_key, {}).items():
                type_holders[h] += cnt
        if blocked_total <= 0:
            continue
        free_cap = max(0, total_cap - blocked_total)
        holder_txt = ", ".join(
            f"{h} ({cnt} periods)"
            for h, cnt in sorted(type_holders.items(), key=lambda kv: (-kv[1], kv[0]))
        )
        rooms_txt = ", ".join(sorted(contested_rooms)[:5])
        if len(contested_rooms) > 5:
            rooms_txt += f" (+{len(contested_rooms) - 5} more)"
        notes.append(
            f"Room type '{type_display[rtype_key]}' needs {req_periods} period(s); "
            f"{blocked_total} of {total_cap} room-period(s) in {rooms_txt} are booked by "
            f"other faculties ({free_cap} free). Blocked by: {holder_txt}."
        )

    for r_key, b_cells in sorted(
        room_blocked_cells.items(), key=lambda kv: len(kv[1]), reverse=True
    )[:5]:
        room = data.rooms[r_key]
        total_r = len(working_days) * len(teaching)
        free_r = max(0, total_r - len(b_cells))
        holder_txt = ", ".join(
            f"{h} ({cnt} periods)"
            for h, cnt in sorted(room_holders[r_key].items(), key=lambda kv: (-kv[1], kv[0]))
        )
        notes.append(
            f"Shared room '{room.code}' has {free_r} of {total_r} period(s) free "
            f"({len(b_cells)} booked externally). Blocked by: {holder_txt}."
        )

    # 2. Shared lecturer pressure from external bookings
    req_teacher_periods: dict[str, int] = defaultdict(int)
    for session in data.sessions:
        for t_name in booked_teachers(session):
            req_teacher_periods[normalize_key(t_name)] += session.weekly_periods

    teacher_notes: list[tuple[int, str]] = []
    for t_key, req_p in req_teacher_periods.items():
        teacher = data.teachers.get(t_key)
        if teacher is None:
            continue
        avail_count = 0
        blocked_count = 0
        t_holders: dict[str, int] = defaultdict(int)
        for day in working_days:
            bookings = teacher_ext.get((t_key, int(day)), ())
            for _blk_idx, blk in teaching:
                if not teacher_allows(teacher, int(day), blk.start, blk.end):
                    continue
                avail_count += 1
                if not bookings:
                    continue
                holders_here = {
                    (b.holder_faculty or _UNKNOWN_HOLDER)
                    for b in bookings
                    if blk.start < b.end and b.start < blk.end
                }
                if holders_here:
                    blocked_count += 1
                    for h in holders_here:
                        t_holders[h] += 1
        if blocked_count <= 0:
            continue
        free_p = max(0, avail_count - blocked_count)
        holder_txt = ", ".join(
            f"{h} ({cnt} periods)"
            for h, cnt in sorted(t_holders.items(), key=lambda kv: (-kv[1], kv[0]))
        )
        teacher_notes.append(
            (
                blocked_count,
                f"Lecturer '{teacher.name}' needs {req_p} period(s); "
                f"{free_p} of {avail_count} available period(s) remain free "
                f"({blocked_count} booked externally). Blocked by: {holder_txt}.",
            )
        )
    for _cnt, line in sorted(teacher_notes, key=lambda kv: (-kv[0], kv[1]))[:5]:
        notes.append(line)

    return notes


def _tight_resources(data: ImportData) -> list[str]:
    notes: list[str] = _external_blocker_diagnostics(data)
    capacity = group_capacity(data.time_blocks, len(data.settings.working_days))
    group_loads = sorted(
        _required_group_periods(data).items(), key=lambda item: item[1], reverse=True
    )
    for group, periods in group_loads[:5]:
        notes.append(
            f"Group '{group}' is scheduled for {periods} of {capacity} weekly periods."
        )
    teacher_loads = sorted(
        _required_teacher_minutes(data).items(), key=lambda item: item[1], reverse=True
    )
    for name, minutes in teacher_loads[:5]:
        notes.append(f"Teacher '{name}' is scheduled for {minutes} minutes per week.")
    return notes


def _resolve_seed(value: int | None) -> int:
    if value is None:
        return random.randrange(1, 2_147_483_647)
    return int(value)


def _hint_choices(
    model: cp_model.CpModel,
    variables: list[list[tuple[_Choice, cp_model.IntVar]]],
    solver: cp_model.CpSolver,
) -> None:
    for entries in variables:
        for _choice, variable in entries:
            model.AddHint(variable, solver.Value(variable))


def solve(data: ImportData, options: SolveOptions | None = None) -> SolveResult:
    started = monotonic()
    options = options or SolveOptions(data.settings.solver_time_limit_seconds)
    limit = max(1, int(options.time_limit_seconds))
    random_seed = _resolve_seed(options.random_seed)
    optimizer_seed = (
        _resolve_seed(None)
        if options.random_seed is None
        else random_seed + 1
    )
    phase_status: dict[str, str] = {}
    phase_timings_ms: dict[str, int] = {}
    if options.cancel_event is not None and options.cancel_event.is_set():
        return _cancelled_result(started, {})

    preflight = _preflight(data)
    if preflight:
        return SolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            tuple(preflight),
            {},
        )

    tasks, task_diagnostics = _build_tasks(data)
    if task_diagnostics:
        return SolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            tuple(task_diagnostics),
            {},
        )

    model, variables = _build_hard_model(data, tasks)
    hard_variables = len(model.Proto().variables)
    hard_constraints = len(model.Proto().constraints)
    model_stats = {
        "hard_variables": hard_variables,
        "hard_constraints": hard_constraints,
        "variables": hard_variables,
        "constraints": hard_constraints,
        "occurrences": len(tasks),
        "choices": sum(len(entries) for entries in variables),
        "workers": _worker_count(),
    }

    phase_one_seconds = min(MAX_PHASE_ONE_SECONDS, max(1.0, limit * TWO_PHASE_FEASIBILITY_SHARE))
    feasibility = _new_solver(
        phase_one_seconds, stop_after_first_solution=True, random_seed=random_seed
    )
    phase_started = monotonic()
    feasibility_status = _status_name(
        feasibility, _solve_with_cancel(feasibility, model, options.cancel_event)
    )
    phase_status["feasibility"] = feasibility_status
    phase_timings_ms["feasibility"] = int((monotonic() - phase_started) * 1000)
    if options.cancel_event is not None and options.cancel_event.is_set():
        return _cancelled_result(started, model_stats)
    if feasibility_status == "MODEL_INVALID":
        return SolveResult(
            "MODEL_INVALID",
            (),
            int((monotonic() - started) * 1000),
            None,
            ("The solver rejected the model as invalid; this is a bug, not bad input.",),
            model_stats,
            phase_status=dict(phase_status),
            phase_timings_ms=dict(phase_timings_ms),
        )

    incumbent: tuple[Placement, ...] | None = None
    first_solution_ms: int | None = None
    if feasibility_status in {"OPTIMAL", "FEASIBLE"}:
        incumbent = _extract(tasks, variables, feasibility)
        if incumbent is not None:
            first_solution_ms = int((monotonic() - started) * 1000)
    elif feasibility_status == "INFEASIBLE":
        return SolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            (
                "No timetable can satisfy all hard constraints (for example a "
                "teacher or group is double-booked no matter what, a room is too "
                "small, or a teacher has too little availability).",
                *_tight_resources(data),
            ),
            model_stats,
            phase_status=dict(phase_status),
            phase_timings_ms=dict(phase_timings_ms),
        )

    objective_terms = _add_objective(model, data, tasks, variables)
    model_stats["variables"] = len(model.Proto().variables)
    model_stats["constraints"] = len(model.Proto().constraints)

    if not objective_terms and incumbent is not None:
        return SolveResult(
            feasibility_status,
            incumbent,
            int((monotonic() - started) * 1000),
            None,
            (),
            model_stats,
            first_solution_ms=first_solution_ms,
            phase_status=dict(phase_status),
            phase_timings_ms=dict(phase_timings_ms),
        )

    if options.cancel_event is not None and options.cancel_event.is_set():
        return _cancelled_result(started, model_stats, first_solution_ms)

    if objective_terms:
        model.Minimize(sum(objective_terms))
    if incumbent is not None:
        _hint_choices(model, variables, feasibility)
    model_stats["variables"] = len(model.Proto().variables)
    model_stats["constraints"] = len(model.Proto().constraints)

    remaining = max(0.1, limit - feasibility.WallTime())
    optimizer = _new_solver(remaining, random_seed=optimizer_seed)
    phase_started = monotonic()
    optimized_status = _status_name(
        optimizer, _solve_with_cancel(optimizer, model, options.cancel_event)
    )
    phase_status["optimizer"] = optimized_status
    phase_timings_ms["optimizer"] = int((monotonic() - phase_started) * 1000)
    if options.cancel_event is not None and options.cancel_event.is_set():
        return _cancelled_result(started, model_stats, first_solution_ms)
    if optimized_status in {"OPTIMAL", "FEASIBLE"}:
        optimized = _extract(tasks, variables, optimizer)
        if optimized is not None:
            objective = float(optimizer.ObjectiveValue())
            bound = float(optimizer.BestObjectiveBound())
            return SolveResult(
                optimized_status,
                optimized,
                int((monotonic() - started) * 1000),
                objective,
                (),
                model_stats,
                first_solution_ms=first_solution_ms,
                objective_bound=bound,
                objective_gap_percent=_gap_percent(objective, bound),
                phase_status=dict(phase_status),
                phase_timings_ms=dict(phase_timings_ms),
            )
    if incumbent is not None:
        return SolveResult(
            "FEASIBLE",
            incumbent,
            int((monotonic() - started) * 1000),
            None,
            (),
            model_stats,
            first_solution_ms=first_solution_ms,
            phase_status=dict(phase_status),
            phase_timings_ms=dict(phase_timings_ms),
        )
    if optimized_status == "INFEASIBLE":
        return SolveResult(
            "INFEASIBLE",
            (),
            int((monotonic() - started) * 1000),
            None,
            (
                "No timetable can satisfy all hard constraints.",
                *_tight_resources(data),
            ),
            model_stats,
            phase_status=dict(phase_status),
            phase_timings_ms=dict(phase_timings_ms),
        )
    return SolveResult(
        "UNKNOWN",
        (),
        int((monotonic() - started) * 1000),
        None,
        (
            f"No complete timetable was found within the {limit}-second limit. "
            "The solver did not prove the data infeasible.",
            "Increase solver_time_limit_seconds in the Settings sheet and try again.",
            *_tight_resources(data),
        ),
        model_stats,
        phase_status=dict(phase_status),
        phase_timings_ms=dict(phase_timings_ms),
    )

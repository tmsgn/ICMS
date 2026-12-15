"""Pure manual adjustment tests (move_session, swap_sessions, can_export)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.modules.timetable.engine.adjust import can_export, move_session, swap_sessions
from app.modules.timetable.engine.keys import normalize_key
from app.modules.timetable.engine.models import (
    Course,
    ImportData,
    Room,
    Section,
    Session,
    Settings,
    Teacher,
    TimeBlock,
)
from app.modules.timetable.engine.solver import SolveOptions, solve
from app.modules.timetable.engine.validator import validate


def _adjust_data(*, working_days: tuple[int, ...] = (1,), extra_room: bool = False) -> ImportData:
    settings = Settings(
        "Manual Adjust Faculty",
        working_days,
        solver_time_limit_seconds=5,
        band_mode=True,
        w_gap=0,
        w_day_length=0,
        w_home_room=0,
        w_afternoon=0,
        w_start=0,
        one_lab_per_half_day=True,
    )
    time_blocks = tuple(
        TimeBlock(
            f"P{index + 1}",
            8 * 60 + index * 60,
            9 * 60 + index * 60,
            "teaching",
            index + 1,
            index + 1,
        )
        for index in range(4)
    )
    teachers = {
        normalize_key("Alice"): Teacher("Alice", "", working_days, None, None, None, None, 1),
    }
    rooms = {
        normalize_key("R1"): Room("R1", "Main", 100, "lecture_hall", ("PROJECTOR",), 1, "Hall 1"),
    }
    if extra_room:
        rooms[normalize_key("H2")] = Room(
            "H2", "Annex", 60, "lecture_hall", ("PROJECTOR",), 2, "Hall 2"
        )
    sections = {
        normalize_key("SE-3A"): Section("SE-3A", "SE", "Computing", 3, 60, 30, 30, 1, "SE 3rd A", ""),
    }
    courses = {normalize_key("C1"): Course("C1", "Algorithms", 3, 1)}
    sessions = (
        Session(
            code="LEC1",
            course_code="C1",
            name="Algorithms",
            session_type="lecture",
            weekly_frequency=1,
            consecutive_periods=1,
            scope="whole_section",
            section_codes=("SE-3A",),
            group=None,
            teachers=("Alice",),
            min_capacity=50,
            required_room_type="lecture_hall",
            required_features=("PROJECTOR",),
            row=1,
        ),
        Session(
            code="LEC2",
            course_code="C1",
            name="Algorithms II",
            session_type="lecture",
            weekly_frequency=1,
            consecutive_periods=1,
            scope="whole_section",
            section_codes=("SE-3A",),
            group=None,
            teachers=("Alice",),
            min_capacity=50,
            required_room_type="lecture_hall",
            required_features=("PROJECTOR",),
            row=2,
        ),
    )
    return ImportData(settings, time_blocks, teachers, rooms, sections, courses, sessions)


def _block_code_for(data: ImportData, start: int) -> str:
    return next(b.code for b in data.time_blocks if b.kind == "teaching" and b.start == start)


def test_valid_manual_move_succeeds_and_allows_export():
    data = _adjust_data()
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    assert solved.status in {"OPTIMAL", "FEASIBLE"}
    initial_report = validate(data, solved.placements)
    assert can_export(initial_report)

    target = solved.placements[0]
    used_starts = {p.start for p in solved.placements if p.day == target.day}
    free_block = next(
        b.code for b in data.time_blocks if b.kind == "teaching" and b.start not in used_starts
    )

    moved = move_session(
        data,
        solved.placements,
        session_code=target.session_code,
        occurrence=target.occurrence,
        day=target.day,
        start_block=free_block,
        room_code=target.room_code,
    )
    assert moved.ok is True
    assert moved.violation_kinds == ()
    assert can_export(moved.report) is True


def test_invalid_manual_move_names_violated_rules_and_blocks_export():
    data = _adjust_data()
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    p0, p1 = solved.placements[0], solved.placements[1]

    # Force a clash by moving p1 onto p0's exact day, start block, and room.
    clashing = move_session(
        data,
        solved.placements,
        session_code=p1.session_code,
        occurrence=p1.occurrence,
        day=p0.day,
        start_block=_block_code_for(data, p0.start),
        room_code=p0.room_code,
    )
    assert clashing.ok is False
    assert can_export(clashing.report) is False
    assert "room_clash" in clashing.violation_kinds
    assert "teacher_clash" in clashing.violation_kinds
    assert "group_clash" in clashing.violation_kinds


def test_invalid_move_unknown_room_names_room_rule():
    data = _adjust_data()
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    target = solved.placements[0]
    bad = move_session(
        data,
        solved.placements,
        session_code=target.session_code,
        occurrence=target.occurrence,
        day=target.day,
        start_block=_block_code_for(data, target.start),
        room_code="NON-EXISTENT-ROOM",
    )
    assert bad.ok is False
    assert can_export(bad.report) is False
    assert "room" in bad.violation_kinds


def test_move_to_new_day_period_and_room_stays_consistent_on_revalidation():
    data = _adjust_data(working_days=(1, 2), extra_room=True)
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    target = solved.placements[0]
    new_day = 2 if target.day == 1 else 1
    new_room = "H2" if target.room_code != "H2" else "R1"
    used_on_new_day = {p.start for p in solved.placements if p.day == new_day}
    free_block = next(
        b for b in data.time_blocks if b.kind == "teaching" and b.start not in used_on_new_day
    )

    moved = move_session(
        data,
        solved.placements,
        session_code=target.session_code,
        occurrence=target.occurrence,
        day=new_day,
        start_block=free_block.code,
        room_code=new_room,
    )
    assert moved.ok is True
    assert can_export(moved.report) is True

    # Independent re-validation produces the exact same report.
    rechecked = validate(data, moved.placements)
    assert rechecked == moved.report
    updated_target = next(
        p
        for p in moved.placements
        if p.session_code == target.session_code and p.occurrence == target.occurrence
    )
    assert (updated_target.day, updated_target.start, updated_target.room_code) == (
        new_day,
        free_block.start,
        new_room,
    )


def test_original_placements_unchanged_for_undo_and_reset():
    data = _adjust_data()
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    original = solved.placements
    p0, p1 = original[0], original[1]

    broken = move_session(
        data,
        original,
        session_code=p1.session_code,
        occurrence=p1.occurrence,
        day=p0.day,
        start_block=_block_code_for(data, p0.start),
        room_code=p0.room_code,
    )
    assert not broken.ok
    # Pure function never mutates the caller's tuple (supports clean undo/reset).
    assert original == solved.placements
    assert can_export(validate(data, original)) is True


def test_swap_sessions_valid_and_preserves_zero_violations():
    data = _adjust_data(working_days=(1, 2), extra_room=True)
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    p0, p1 = solved.placements[0], solved.placements[1]

    swapped = swap_sessions(
        data,
        solved.placements,
        first_session_code=p0.session_code,
        first_occurrence=p0.occurrence,
        second_session_code=p1.session_code,
        second_occurrence=p1.occurrence,
    )
    assert swapped.ok is True
    assert can_export(swapped.report) is True
    new_p0 = next(p for p in swapped.placements if p.session_code == p0.session_code)
    new_p1 = next(p for p in swapped.placements if p.session_code == p1.session_code)
    assert (new_p0.day, new_p0.start, new_p0.room_code) == (p1.day, p1.start, p1.room_code)
    assert (new_p1.day, new_p1.start, new_p1.room_code) == (p0.day, p0.start, p0.room_code)


def test_swap_sessions_reports_violation_when_room_capacity_too_small():
    base = _adjust_data(working_days=(1, 2), extra_room=True)
    # Make LEC1 need 80 seats (fits R1=100, not H2=60)
    sessions = tuple(
        replace(s, min_capacity=80) if s.code == "LEC1" else s for s in base.sessions
    )
    data = replace(base, sessions=sessions)
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    # Move LEC2 into H2 first (valid, needs 50 <= 60)
    p_lec1 = next(p for p in solved.placements if p.session_code == "LEC1")
    p_lec2 = next(p for p in solved.placements if p.session_code == "LEC2")
    moved = move_session(
        data,
        solved.placements,
        session_code="LEC2",
        occurrence=0,
        day=p_lec2.day,
        start_block=_block_code_for(data, p_lec2.start),
        room_code="H2",
    )
    assert moved.ok
    # Now swap LEC1 (needs 80) into H2 (cap 60) -> room_capacity violation!
    swapped = swap_sessions(
        data,
        moved.placements,
        first_session_code=p_lec1.session_code,
        second_session_code="LEC2",
    )
    assert swapped.ok is False
    assert can_export(swapped.report) is False
    assert "room_capacity" in swapped.violation_kinds


def test_can_export_false_for_none_and_invalid_move_errors():
    assert can_export(None) is False
    data = _adjust_data()
    solved = solve(data, SolveOptions(time_limit_seconds=3, random_seed=1))
    with pytest.raises(ValueError, match="Unknown session"):
        move_session(
            data, solved.placements, session_code="NOPE", day=1, start_block="P1", room_code="R1"
        )
    with pytest.raises(ValueError, match="Unknown teaching time block"):
        move_session(
            data, solved.placements, session_code="LEC1", day=1, start_block="BAD", room_code="R1"
        )
    with pytest.raises(ValueError, match="itself"):
        swap_sessions(
            data, solved.placements, first_session_code="LEC1", second_session_code="LEC1"
        )
